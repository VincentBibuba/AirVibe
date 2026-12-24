"""One dictation from key press to typed text, and what AirVibe learns from it afterwards.

Hold the dictation key: while the user talks, the text around the cursor is read (airvibe.focus_context)
and, with ``dictate_stream``, partial text appears on the overlay (airvibe.stt.streaming). On release the
whole recording is transcribed as before. Then:

- text was selected in the field when dictation started (``dictate_rewrite``): the words are an
  instruction for it and the fast model's result replaces the selection (airvibe.rewrite);
- otherwise the words are cleaned up (airvibe.polish, unless off, the raw key or "原样输入") and typed.

``raw`` (the raw key, or the "原样输入" switch: ``dictate_verbatim``) types exactly what was heard: the
speech model's text with the corrections and hotwords applied, no polish and no rewrite (with text
selected, the words replace it as typing does). Partial text and learned words work as usual: what the
user corrects afterwards is then exactly what the speech model got wrong.

Escape between release and typing cancels: nothing is typed. It is watched from the release on; pressed while
the speech model still works, it takes effect when the text is there. With ``dictate_learn`` the field is read
again ``dictate_learn_after_s`` later and the words the user corrected are proposed (airvibe.vocab).

Everything here runs on the event loop; the recording, the speech model and UI Automation run in threads,
and the partial-text worker hands its text back through ``loop.call_soon_threadsafe``.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from . import focus_context
from .dictate import log_dictation, type_text
from .focus_context import FocusContext
from .stt.streaming import PartialTranscriber
from .vibe import VibeStt, apply_corrections
from .vocab import Vocabulary, corrections_between, locate_edit, looks_garbled

log = logging.getLogger(__name__)

MIN_AUDIO_S = 0.3


def _was_heard(wrong: str, heard: str) -> bool:
    return wrong.lower() in heard.lower() if wrong.isascii() else wrong in heard


class CorrectionWatcher:
    """Reads the field again a while after a dictation and proposes the words the user corrected."""

    def __init__(self, vocab: Vocabulary, emit: Callable[[dict], None], read_field=focus_context.read_field,
                 delay_s: float = 8.0) -> None:
        self.vocab = vocab
        self.emit = emit
        self.read_field = read_field
        self.delay_s = delay_s
        self._timer: asyncio.TimerHandle | None = None
        self._job: tuple | None = None
        self._tasks: set[asyncio.Task] = set()

    def watch(self, typed: str, heard: str, ctx: FocusContext) -> None:
        """Check this dictation later (a newer one checks the previous one first: see :meth:`flush`)."""
        self.cancel()
        self._job = (typed, heard, ctx)
        self._timer = asyncio.get_running_loop().call_later(self.delay_s, self._fire)

    def _fire(self) -> None:
        job, self._job, self._timer = self._job, None, None
        if job:
            task = asyncio.ensure_future(self.check(*job))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    def flush(self) -> None:
        """A new dictation starts: check the pending one now, before more text lands in the same field."""
        if self._timer:
            self._timer.cancel()
            self._fire()

    def cancel(self) -> None:
        if self._timer:
            self._timer.cancel()
        self._timer, self._job = None, None

    async def check(self, typed: str, heard: str, ctx: FocusContext) -> list:
        field = await asyncio.to_thread(self.read_field)
        if not field.text or (ctx.app and field.app and field.app != ctx.app):
            return []  # another app has the focus now, or nothing readable
        region = locate_edit(field.text, ctx.before, ctx.after, typed)
        if region is None:
            return []
        if looks_garbled(typed, region):
            log.info("dictation not learned from: the field differs too much from what was typed")
            return []
        found = []
        for wrong, right in corrections_between(typed, region)[:3]:
            p = self.vocab.propose(wrong, right, heard=_was_heard(wrong, heard), app=ctx.app)
            if p is None:
                continue
            found.append(p)
            learned = p.key in self.vocab.learned
            log.info("dictation correction %r -> %r (%d×%s)", wrong, right, p.count, ", learned" if learned else "")
            self.emit({"type": "vocab_proposed", "key": p.key, "wrong": p.wrong, "right": p.right, "count": p.count,
                       "learned": learned, "repeat": self.vocab.repeat})
        return found


class Dictation:
    """One hold of the dictation key. Create it on the event loop and ``await run()``."""

    def __init__(self, *, stt: VibeStt, ptt, emit: Callable[[dict], None], get_engine: Callable[[], object],
                 transcribe: Callable[[object, np.ndarray], str], router_get: Callable[[], object] | None = None,
                 raw: bool = False, typer: Callable[[str], bool] = type_text,
                 capture: Callable[[], FocusContext] = focus_context.capture,
                 watcher: CorrectionWatcher | None = None, arm_cancel=None, data_dir: Path | None = None,
                 idle_state: Callable[[], str] = lambda: "idle",
                 on_polish_fail: Callable[[str], object] | None = None,
                 on_nothing_heard: Callable[[float], object] | None = None) -> None:
        self.stt = stt
        self.ptt = ptt  # airvibe.vibe.PushToTalk or a stand-in: record() (blocking), stop(), discarded, on_audio
        self.emit = emit
        self.get_engine = get_engine  # blocking; the speech model (it may still be loading)
        self.transcribe = transcribe  # blocking (engine, audio) -> heard text ("" for noise / hallucination)
        self.router_get = router_get or (lambda: None)
        self.raw = raw
        self.typer = typer
        self.capture = capture
        self.watcher = watcher
        self.arm_cancel = arm_cancel  # arm_cancel(callback) -> disarm(): Escape calls callback (from any thread)
        self.data_dir = data_dir
        self.idle_state = idle_state
        self.on_polish_fail = on_polish_fail  # why the cleanup failed (the server says it once per run)
        self.on_nothing_heard = on_nothing_heard  # seconds the key was held when no speech was heard
        self.timings: dict[str, float] = {}
        self._esc: asyncio.Event | None = None  # set by Escape between the release and typing

    def _terms(self) -> list[str]:
        return list(self.stt.hotwords) + list(dict.fromkeys(self.stt.corrections.values()))

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        polish_on = self.stt.polishes(raw_key=self.raw)
        rewrite_on = self.stt.dictate_rewrite and not self.raw
        self.emit({"type": "vibe_state", "state": "listening", "dictate": True})
        if self.watcher:
            self.watcher.flush()
        # where the text will go, read while the user is still talking (it costs nothing then)
        need_ctx = self.stt.dictate_context and (polish_on or rewrite_on or self.stt.dictate_learn)
        ctx_task = asyncio.ensure_future(asyncio.to_thread(self.capture)) if need_ctx else None
        partial = None
        if self.stt.dictate_stream:
            partial = PartialTranscriber(
                self.get_engine, lambda text: loop.call_soon_threadsafe(self._post_partial, text),
                hotwords=self._terms(), every_s=self.stt.dictate_stream_every_s,
                fix=lambda s: apply_corrections(s, self.stt.corrections) if self.stt.corrections else s)
            self.ptt.on_audio = partial.feed
            partial.start()
        try:
            audio = await asyncio.to_thread(self.ptt.record)
        except BaseException:
            if partial:
                await asyncio.to_thread(partial.stop)
            raise
        released = time.perf_counter()
        # Escape from the release on, before waiting for the partial text (an Escape 0.1 s after the release was
        # missed while it waited): while the speech model works it cannot be stopped, so it is
        # checked when the text is there; during the clean-up or the rewrite it cancels at once (_cancellable)
        disarm = self._arm_escape(loop)
        try:
            spoke = not self.ptt.discarded and audio.size >= 16000 * MIN_AUDIO_S
            if spoke:  # said at the release: the partial text may wait for a model that is being loaded (D107)
                self.emit({"type": "vibe_state", "state": "transcribing", "dictate": True,
                           **({"verbatim": True} if self.raw else {})})
            wait_ms = await asyncio.to_thread(partial.stop) if partial else 0.0
            self.timings["partial_wait_ms"] = wait_ms
            heard = ""
            if spoke:
                heard = await asyncio.to_thread(self._final, audio, partial)
            self.timings["final_ms"] = (time.perf_counter() - released) * 1000
            ctx = await ctx_task if ctx_task else None
            if not heard:
                if not audio.size and not self.ptt.discarded and self.on_nothing_heard:
                    self.on_nothing_heard(getattr(self.ptt, "listened_s", 0.0))
                self.emit({"type": "vibe_state", "state": self.idle_state()})
                return
            log.info("dictation final text %.0f ms after release (waited %.0f ms for a partial)",
                     self.timings["final_ms"], wait_ms)
            from .rewrite import reason_not_to_rewrite

            rewrite = rewrite_on and ctx is not None and not reason_not_to_rewrite(ctx)
            if self._esc is not None and self._esc.is_set():  # Escape while the speech model worked
                self._cancelled(heard, rewrite=rewrite)
            elif rewrite and ctx is not None:
                await self._rewrite(heard, ctx)
            else:
                await self._dictate(heard, ctx, polish_on)
            self.emit({"type": "vibe_state", "state": self.idle_state()})
        finally:
            if disarm:
                disarm()

    def _post_partial(self, text: str) -> None:  # on the event loop
        self.emit({"type": "vibe_partial", "text": text, "dictate": True})

    def _final(self, audio: np.ndarray, partial: PartialTranscriber | None) -> str:
        # the partial worker's engine remembers the language of the phrases it already checked
        eng = partial.engine if partial is not None and partial.engine is not None else self.get_engine()
        return self.transcribe(eng, audio)

    def _arm_escape(self, loop: asyncio.AbstractEventLoop):
        """Start watching Escape (``self._esc`` is set when it is pressed); the function that stops it, or None."""
        if not self.arm_cancel:
            self._esc = None
            return None
        esc = self._esc = asyncio.Event()
        return self.arm_cancel(lambda: loop.call_soon_threadsafe(esc.set))

    async def _cancellable(self, coro):
        """(result, cancelled): Escape before ``coro`` finishes cancels it."""
        hit = self._esc
        if hit is None:
            return await coro, False
        if hit.is_set():
            coro.close()
            return None, True
        work, esc = asyncio.ensure_future(coro), asyncio.ensure_future(hit.wait())
        try:
            await asyncio.wait({work, esc}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            esc.cancel()
        if work.done() and not hit.is_set():
            return work.result(), False
        work.cancel()
        return None, True

    def _cancelled(self, heard: str, rewrite: bool = False) -> None:
        self.emit({"type": "vibe_dictated", "text": heard, "raw": heard, "ok": False, "cancelled": True,
                   **({"rewrite": True} if rewrite else {})})

    async def _dictate(self, heard: str, ctx: FocusContext | None, polish_on: bool) -> None:
        from .polish import polish
        from .vibe import split_send

        mode = self.stt.dictate_send
        send = mode == "always"
        if mode == "said":  # "…，发送": the words go in, then Enter sends them (the agent's prompt submits)
            heard, send = split_send(heard)
        text, polished = heard, False
        if polish_on:
            t0 = time.perf_counter()
            res, cancelled = await self._cancellable(polish(self.router_get(), heard, ctx, self._terms(), on_fail=self.on_polish_fail))
            if cancelled:
                self._cancelled(heard)
                return
            text, polished = res
            log.info("dictation polish %s in %.0f ms", "applied" if polished else "skipped",
                     (time.perf_counter() - t0) * 1000)
        ok = await asyncio.to_thread(self.typer, text)
        if ok and send:
            ok = await asyncio.to_thread(self.typer, "\n")  # a real Enter key (airvibe.dictate)
        self.emit({"type": "vibe_dictated", "text": text, "raw": heard, "polished": polished, "ok": ok,
                   **({"sent": True} if send else {})})
        if self.data_dir is not None:
            log_dictation(self.data_dir, heard, text, polished, ctx, **({"verbatim": True} if self.raw else {}))
        if ok and self.watcher and ctx is not None and self.stt.dictate_learn and (ctx.control or ctx.before or ctx.after):
            self.watcher.watch(text, heard, ctx)

    async def _rewrite(self, instruction: str, ctx: FocusContext) -> None:
        from .rewrite import rewrite

        self.emit({"type": "vibe_state", "state": "transcribing", "dictate": True, "rewrite": True})
        t0 = time.perf_counter()
        out, cancelled = await self._cancellable(rewrite(self.router_get(), instruction, ctx, self._terms()))
        if cancelled:
            self._cancelled(instruction, rewrite=True)
            return
        log.info("dictation rewrite %s in %.0f ms", "done" if out else "failed", (time.perf_counter() - t0) * 1000)
        if out is None:
            self.emit({"type": "vibe_dictated", "text": instruction, "raw": instruction, "ok": False, "rewrite": True,
                       "reason": "rewrite failed"})
            return
        now = await asyncio.to_thread(self.capture)  # the selection may have changed while the model worked
        if self._esc is not None and self._esc.is_set():  # Escape while it was read (up to 0.8 s)
            self._cancelled(instruction, rewrite=True)
            return
        if now.selected.strip() != ctx.selected.strip():
            self.emit({"type": "vibe_dictated", "text": out, "raw": instruction, "ok": False, "rewrite": True,
                       "reason": "selection changed"})
            return
        ok = await asyncio.to_thread(self.typer, out)
        self.emit({"type": "vibe_dictated", "text": out, "raw": instruction, "polished": True, "ok": ok, "rewrite": True})
        if self.data_dir is not None:
            log_dictation(self.data_dir, instruction, out, True, ctx, rewrite=True)
