"""Voice activity detection and speech chunking.

``SileroVad`` scores 32 ms frames with Silero VAD v6 (ONNX, in kanpe/assets: the file faster-whisper 1.2 ships,
MIT; onnxruntime runs it, so neither PyTorch nor faster-whisper is needed). ``Chunker`` is pure logic: feed frames and their speech probability, get speech chunks cut
at short pauses (for a fast transcript) and told when a turn has ended (a longer pause).
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

FRAME = 512  # samples per Silero frame at 16 kHz (32 ms)
SR = 16000
_CONTEXT = 64


def _silero_path() -> Path:
    return Path(__file__).resolve().parent.parent / "assets" / "silero_vad_v6.onnx"


_sessions: dict[str, object] = {}  # model path -> its ONNX session, shared by every SileroVad (it keeps no state)
_sessions_lock = threading.Lock()


def _session(path: str):
    """The ONNX session of the model at ``path``, built once per process. Building it the first time costs seconds
    on a freshly installed PC (importing onnxruntime, the virus scan of its DLLs): a recording that built its own
    lost the first words (the public build's round-2 audit, M2). ``InferenceSession.run`` may be called from several
    threads at once."""
    with _sessions_lock:
        sess = _sessions.get(path)
        if sess is None:
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.inter_op_num_threads = 1
            opts.intra_op_num_threads = 1
            opts.log_severity_level = 4
            sess = _sessions[path] = ort.InferenceSession(path, providers=["CPUExecutionProvider"], sess_options=opts)
        return sess


def warm_up() -> None:
    """Build the shared session now (the engine does this at start, so the first push-to-talk does not wait)."""
    _session(str(_silero_path()))


class SileroVad:
    def __init__(self) -> None:
        self._sess = _session(str(_silero_path()))
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._ctx = np.zeros(_CONTEXT, dtype=np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        x = np.concatenate([self._ctx, frame]).astype(np.float32)[None, :]
        out, self._h, self._c = self._sess.run(None, {"input": x, "h": self._h, "c": self._c})
        self._ctx = frame[-_CONTEXT:]
        return float(np.asarray(out).reshape(-1)[0])


@dataclass
class Chunk:
    audio: np.ndarray
    t0: float  # seconds from the start of the track
    t1: float
    turn_end: bool = False  # True when the pause after this chunk ends the speaker's turn


@dataclass
class ChunkerConfig:
    threshold: float = 0.5
    min_chunk_s: float = 1.0  # a shorter chunk waits for a longer pause
    max_chunk_s: float = 12.0  # cut long speech at the quietest point near this length
    pause_s: float = 0.35  # pause that ends a chunk
    turn_pause_s: float = 1.0  # pause that ends a turn
    preroll_s: float = 0.2
    min_speech_s: float = 0.25  # less speech than this is a click or a cough


class Chunker:
    def __init__(self, cfg: ChunkerConfig | None = None) -> None:
        self.cfg = cfg = cfg or ChunkerConfig()
        fps = SR / FRAME
        self._min = int(cfg.min_chunk_s * fps)
        self._max = int(cfg.max_chunk_s * fps)
        self._pause = max(1, int(cfg.pause_s * fps))
        self._turn = max(self._pause, int(cfg.turn_pause_s * fps))
        self._min_speech = max(1, int(cfg.min_speech_s * fps))
        self._split_window = max(1, int(0.4 * fps))
        self._pre: deque[np.ndarray] = deque(maxlen=max(1, int(cfg.preroll_s * fps)))
        self._buf: list[tuple[np.ndarray, bool]] = []
        self._buf_t0 = 0.0
        self._silence = 0
        self._frames = 0  # frames seen, for timestamps
        self._open_turn = False  # speech emitted since the last turn end
        self._last_chunk: Chunk | None = None

    @property
    def in_speech(self) -> bool:
        return bool(self._buf)

    @property
    def turn_open(self) -> bool:
        """Speech was emitted and the pause that ends the turn has not come yet."""
        return self._open_turn

    def feed(self, frame: np.ndarray, prob: float) -> list[Chunk]:
        self._frames += 1
        now = self._frames * FRAME / SR
        speech = prob >= self.cfg.threshold
        out: list[Chunk] = []
        if not self._buf:
            if speech:
                self._buf = [(f, False) for f in self._pre] + [(frame, True)]
                self._buf_t0 = now - len(self._buf) * FRAME / SR
                self._pre.clear()
                self._silence = 0
            else:
                self._pre.append(frame)
                if self._open_turn:
                    self._silence += 1
                    if self._silence >= self._turn:
                        out += self._end_turn()
            return out
        self._buf.append((frame, speech))
        self._silence = 0 if speech else self._silence + 1
        n = len(self._buf)
        if (self._silence >= self._pause and n >= self._min) or self._silence >= 2 * self._pause:
            out += self._emit(self._buf, now)
            self._buf = []
            # keep counting the pause so the turn can end while no new speech arrives
            if self._silence >= self._turn:
                out += self._end_turn()
            return out
        if n >= self._max:
            window = self._buf[-self._split_window:]
            cut = n - self._split_window + int(np.argmin([float(np.mean(f * f)) for f, _ in window])) + 1
            head, self._buf = self._buf[:cut], self._buf[cut:]
            t_cut = self._buf_t0 + cut * FRAME / SR
            out += self._emit(head, t_cut)
            self._buf_t0 = t_cut
            if not any(s for _, s in self._buf):
                self._silence = len(self._buf)
        return out

    def flush(self) -> list[Chunk]:
        now = self._frames * FRAME / SR
        out = self._emit(self._buf, now) if self._buf else []
        self._buf = []
        return out + self._end_turn()

    def _emit(self, items: list[tuple[np.ndarray, bool]], t1: float) -> list[Chunk]:
        if sum(1 for _, s in items if s) < self._min_speech:
            return []
        audio = np.concatenate([f for f, _ in items])
        self._open_turn = True
        self._last_chunk = Chunk(audio, self._buf_t0, t1)
        return [self._last_chunk]

    def _end_turn(self) -> list[Chunk]:
        """Mark the turn as ended by emitting an empty chunk flagged turn_end."""
        if not self._open_turn:
            return []
        self._open_turn = False
        now = self._frames * FRAME / SR
        return [Chunk(np.zeros(0, dtype=np.float32), now, now, turn_end=True)]
