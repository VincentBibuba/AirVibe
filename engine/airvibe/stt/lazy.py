"""Load the speech model in the background so recording never waits for it, and let it go when nobody speaks.

Loading a speech model takes seconds (on a CPU the first time up to a minute). ``LazyEngine`` starts loading at
once in a thread and warms the model up; anything that transcribes before it is ready simply waits, while the
audio is already being recorded.

A loaded model keeps gigabytes of memory. After ``rest_after()`` seconds without a use (and while ``busy()`` says
no) it is let go; the next :meth:`start`, :meth:`get` or transcription loads it again (D107).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import numpy as np

from ..memguard import free_gpu_cache

log = logging.getLogger(__name__)

CHECK_EVERY_S = 10.0  # how often a loaded engine looks whether it may rest


class _Load:
    """One loading of the model: what waits for it keeps this object, whatever is let go or loaded later."""

    def __init__(self) -> None:
        self.ready = threading.Event()
        self.engine = None
        self.error: BaseException | None = None


class LazyEngine:
    prewarmed = True  # the transcriber need not run its own warm-up on the event loop

    def __init__(self, loader: Callable[[], object], start: bool = True, rest_after: Callable[[], float] | None = None,
                 busy: Callable[[], bool] | None = None, clock: Callable[[], float] = time.monotonic,
                 check_every_s: float = CHECK_EVERY_S) -> None:
        """``rest_after``: seconds without a use before the model is let go, read at every look (0 = never);
        ``busy``: something needs the model now, it is always kept."""
        self._loader = loader
        self._rest_after, self._busy, self._clock, self._check_every_s = rest_after, busy, clock, check_every_s
        self._lock = threading.Lock()
        self._freeing = threading.Lock()  # held while a model is let go: the next one loads when its memory is free
        self._now: _Load | None = None  # the model in use or being loaded
        self._using = 0  # recognitions running now
        self._used = clock()
        self._rested = False  # it was let go at least once: a load that fails after that is tried again
        if start:
            self.start()

    def start(self) -> None:
        self._start()

    def _start(self) -> _Load:
        with self._lock:
            self._used = self._clock()
            now = self._now
            if now is None or (now.error is not None and self._rested):
                now = self._now = _Load()
                threading.Thread(target=self._run, args=(now,), name="stt-load", daemon=True).start()
            return now

    def _run(self, load: _Load) -> None:
        self._fill(load)
        if load.error is not None or self._rest_after is None:
            return
        while self._now is load:  # this thread then watches the model it loaded
            time.sleep(self._check_every_s)
            try:
                self.rest_if_idle()
            except Exception:
                log.warning("looking whether the speech model may rest failed", exc_info=True)

    def _fill(self, load: _Load) -> None:
        try:
            with self._freeing:
                eng = self._loader()
            try:
                eng.transcribe((0.01 * np.random.default_rng(0).standard_normal(16000)).astype(np.float32))
            except Exception:
                log.warning("STT warm-up failed", exc_info=True)
            load.engine = eng
        except BaseException as e:
            log.exception("loading the speech model failed")
            load.error = e
        finally:
            with self._lock:
                self._used = self._clock()
            load.ready.set()

    def rest_if_idle(self) -> bool:
        """Let the model go when it was not used for ``rest_after()`` seconds and nothing needs it; True if so."""
        after = self._rest_after() if self._rest_after else 0
        with self._freeing:
            with self._lock:
                load = self._now
                if load is None or load.engine is None:
                    return False
                if self._using or (self._busy is not None and self._busy()):
                    self._used = self._clock()
                    return False
                if after <= 0 or self._clock() - self._used < after:
                    return False
                self._now, self._rested = None, True
            log.info("nobody spoke for %.0f min: the speech model is let go until the next word", after / 60)
            load.engine = None
            free_gpu_cache(idle=True)
        return True

    @property
    def started(self) -> bool:
        """The model is loaded, being loaded, or failed to load (not: never asked for, or let go)."""
        return self._now is not None

    @property
    def loaded(self):
        """The engine itself when it is loaded, else None (never loads it)."""
        load = self._now
        return load.engine if load is not None else None

    @property
    def ready(self) -> bool:
        return self.loaded is not None

    def get(self, timeout: float | None = None):
        load = self._start()
        if not load.ready.wait(timeout):
            raise TimeoutError("speech model still loading")
        if load.error is not None:
            raise RuntimeError(f"speech model failed to load: {load.error}") from load.error
        return load.engine

    @property
    def name(self) -> str:
        return getattr(self.loaded, "name", "?") if self.ready else "loading"

    @contextmanager
    def _in_use(self) -> Iterator[object]:
        """The engine for one use; it is not let go before that is over."""
        with self._lock:
            self._using += 1
        try:
            yield self.get()
        finally:
            with self._lock:
                self._using -= 1
                self._used = self._clock()

    def transcribe(self, *args, **kwargs):
        with self._in_use() as eng:
            return eng.transcribe(*args, **kwargs)

    def __getattr__(self, attr):  # decode, language_probs, ... (engine-specific helpers)
        if attr.startswith("_"):
            raise AttributeError(attr)
        with self._in_use() as eng:
            value = getattr(eng, attr)
        if not callable(value):
            return value

        def call(*args, **kwargs):  # looked up again: the model may have been let go since
            with self._in_use() as eng:
                return getattr(eng, attr)(*args, **kwargs)

        return call
