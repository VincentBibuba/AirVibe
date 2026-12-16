"""The microphones on Windows: WASAPI through PyAudioWPatch (``airvibe devices``, the default microphone)."""

from __future__ import annotations

from dataclasses import (
    dataclass,
)


@dataclass
class DeviceInfo:
    index: int
    name: str
    samplerate: int
    channels: int


def _pa():
    import pyaudiowpatch as pa  # imported lazily so non-Windows installs can import the package

    return pa


def list_devices() -> dict[str, list[DeviceInfo]]:
    pa = _pa()
    p = pa.PyAudio()
    try:
        wasapi = p.get_host_api_info_by_type(pa.paWASAPI)
        mics = []
        for i in range(p.get_device_count()):
            d = p.get_device_info_by_index(i)
            if d["hostApi"] != wasapi["index"]:
                continue
            if d["maxInputChannels"] > 0 and not d.get("isLoopbackDevice", False):
                mics.append(DeviceInfo(i, d["name"], int(d["defaultSampleRate"]), int(d["maxInputChannels"])))
        return {"mic": mics}
    finally:
        p.terminate()


def default_mic() -> DeviceInfo:
    pa = _pa()
    p = pa.PyAudio()
    try:
        wasapi = p.get_host_api_info_by_type(pa.paWASAPI)
        d = p.get_device_info_by_index(wasapi["defaultInputDevice"])
        return DeviceInfo(d["index"], d["name"], int(d["defaultSampleRate"]), int(d["maxInputChannels"]))
    finally:
        p.terminate()


