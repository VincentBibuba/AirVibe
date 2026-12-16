"""Load the speech model in the background so recording never waits for it.

Loading a speech model takes seconds (on a CPU the first time up to a minute). ``LazyEngine`` starts loading at
once in a thread and warms the model up; anything that transcribes before it is ready simply waits, while the
audio is already being recorded.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

import numpy as np

log = logging.getLogger(__name__)


class LazyEngine:
    prewarmed = True  # the transcriber need not run its own warm-up on the event loop

    def __init__(self, loader: Callable[[], object], start: bool = True) -> None:
        self._loader = loader
        self._inner = None
        self._error: BaseException | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        if start:
            self.start()

    def start(self) -> None:
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._load, name="stt-load", daemon=True)
                self._thread.start()

    def _load(self) -> None:
        try:
            eng = self._loader()
            try:
                eng.transcribe((0.01 * np.random.default_rng(0).standard_normal(16000)).astype(np.float32))
            except Exception:
                log.warning("STT warm-up failed", exc_info=True)
            self._inner = eng
        except BaseException as e:
            log.exception("loading the speech model failed")
            self._error = e
        finally:
            self._ready.set()

    @property
    def ready(self) -> bool:
        return self._ready.is_set() and self._inner is not None

    def get(self, timeout: float | None = None):
        self.start()
        if not self._ready.wait(timeout):
            raise TimeoutError("speech model still loading")
        if self._error is not None:
            raise RuntimeError(f"speech model failed to load: {self._error}") from self._error
        return self._inner

    @property
    def name(self) -> str:
        return getattr(self._inner, "name", "?") if self.ready else "loading"

    def transcribe(self, *args, **kwargs):
        return self.get().transcribe(*args, **kwargs)

    def __getattr__(self, attr):  # decode, language_probs, ... (engine-specific helpers)
        if attr.startswith("_"):
            raise AttributeError(attr)
        return getattr(self.get(), attr)
