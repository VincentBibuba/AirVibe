"""The default microphone (and loudspeaker) on every platform, for vibe mode's push-to-talk and the voice.

Windows keeps PyAudioWPatch (WASAPI). macOS and Linux use sounddevice, whose
wheels carry PortAudio on macOS (Linux needs the system's libportaudio2). On macOS the first recording makes
the system ask for microphone access for the terminal or app that started the engine.

Both give float32 samples at the device's own rate; callers resample to 16 kHz.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

import numpy as np


@dataclass
class Mic:
    name: str
    samplerate: int
    channels: int
    index: int | None = None  # the device index of the layer underneath (None = its default)


def default_mic() -> Mic:
    """The system's default input device; raises when there is none (or no audio layer)."""
    if sys.platform == "win32":
        from .capture import default_mic as wasapi_mic  # looked up at call time: tests replace it

        d = wasapi_mic()
        return Mic(d.name, int(d.samplerate), int(d.channels), d.index)
    import sounddevice as sd

    d = sd.query_devices(kind="input")
    if not d or int(d.get("max_input_channels", 0)) < 1:
        raise RuntimeError("no default input device")
    return Mic(str(d["name"]), int(d["default_samplerate"]), int(d["max_input_channels"]), d.get("index"))


def list_devices() -> dict[str, list[Mic]]:
    """macOS and Linux: every input device, as ``airvibe devices`` prints them (Windows: airvibe.audio.capture)."""
    import sounddevice as sd

    return {"mic": [Mic(str(d["name"]), int(d["default_samplerate"]), int(d["max_input_channels"]), i)
                    for i, d in enumerate(sd.query_devices()) if int(d["max_input_channels"]) > 0]}


class MicStream:
    """An open input stream on ``mic``: ``read(frames)`` blocks and returns mono float32 at ``mic.samplerate``."""

    def __init__(self, mic: Mic, block_s: float = 0.03) -> None:
        self.mic = mic
        self.block = int(mic.samplerate * block_s)
        self._channels = max(1, mic.channels)
        if sys.platform == "win32":
            import pyaudiowpatch as pa

            self._pa = pa.PyAudio()
            self._stream = self._pa.open(format=pa.paFloat32, channels=self._channels, rate=mic.samplerate,
                                         input=True, input_device_index=mic.index, frames_per_buffer=self.block)
        else:
            import sounddevice as sd

            self._channels = 1  # PortAudio mixes down for us on every host API sounddevice uses
            self._pa = None
            self._stream = sd.InputStream(samplerate=mic.samplerate, channels=1, dtype="float32",
                                          device=mic.index, blocksize=self.block)
            self._stream.start()

    def read(self, frames: int | None = None) -> np.ndarray:
        n = frames or self.block
        if self._pa is not None:
            raw = np.frombuffer(self._stream.read(n, exception_on_overflow=False), dtype=np.float32)
        else:
            data, _overflowed = self._stream.read(n)
            raw = np.asarray(data, dtype=np.float32).reshape(-1, 1)[:, 0] if self._channels == 1 else data
        if self._channels > 1:
            raw = raw.reshape(-1, self._channels).mean(axis=1)
        return raw

    def close(self) -> None:
        try:
            if self._pa is not None:
                self._stream.stop_stream()
                self._stream.close()
            else:
                self._stream.stop()
                self._stream.close()
        finally:
            if self._pa is not None:
                self._pa.terminate()


class SpeakerStream:
    """The default output device, mono float32 at ``rate``: ``write`` blocks until there is room."""

    def __init__(self, rate: int, block_s: float = 0.04) -> None:
        if sys.platform == "win32":
            import pyaudiowpatch as pa

            self._pa = pa.PyAudio()
            self._stream = self._pa.open(format=pa.paFloat32, channels=1, rate=rate, output=True,
                                         frames_per_buffer=int(rate * block_s))
        else:
            import sounddevice as sd

            self._pa = None
            self._stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", blocksize=int(rate * block_s))
            self._stream.start()

    def write(self, block: np.ndarray) -> None:
        x = np.ascontiguousarray(block, dtype=np.float32)
        if self._pa is not None:
            self._stream.write(x.tobytes())
        else:
            self._stream.write(x.reshape(-1, 1))

    def close(self, drop: bool) -> None:
        try:
            if self._pa is not None:
                if not drop:
                    self._stream.stop_stream()  # lets the buffer play out
                self._stream.close()  # closing an active stream discards what is still buffered (Pa_CloseStream)
            else:
                (self._stream.abort if drop else self._stream.stop)()
                self._stream.close()
        finally:
            if self._pa is not None:
                self._pa.terminate()
