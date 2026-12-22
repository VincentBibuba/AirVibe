# Third-party software and models

AirVibe itself is under the Apache License 2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)). Except for what
"Bundled files" names, it does not bundle the software or models below: the setup downloads them from their own sources
(PyPI, npm, Hugging Face) onto your computer, under their own licenses. This list names what is fetched and the license
each declares; the package or model card is the authority.

## Python packages (engine)

| Package | Used for | License |
|---|---|---|
| numpy | audio arrays | BSD-3-Clause (and bundled parts: 0BSD, MIT, Zlib, CC0-1.0) |
| soundfile | reading and writing audio | BSD-3-Clause |
| soxr (python-soxr) | resampling | LGPL-2.1-or-later |
| pydantic | data models | MIT |
| anyio | async I/O | MIT |
| rapidfuzz | fuzzy matching of names and words | MIT |
| aec-audio-processing (Windows) | echo cancellation | BSD-3-Clause |
| pyaudiowpatch (Windows) | microphone | Apache-2.0 |
| sounddevice (macOS, Linux) | microphone | MIT |
| pynput | the held keys | LGPL-3.0 |
| mss | screenshots | MIT |
| comtypes (Windows) | UI Automation | MIT |
| sherpa-onnx | CPU speech engines | Apache-2.0 |
| onnxruntime | voice activity (Silero VAD) | MIT |
| faster-whisper (only with the Whisper engine) | Whisper engine | MIT |
| av (PyAV, a dependency of faster-whisper: only with the Whisper engine) | not used by AirVibe | BSD-3-Clause; the FFmpeg in its Windows and macOS packages is built with x264 and x265 (GPL-2.0-or-later) |
| qwen-asr | Qwen3-ASR engine (GPU) | Apache-2.0 |
| funasr | Fun-ASR-Nano engine (GPU) | MIT |
| torch (PyTorch) | GPU engines | BSD-3-Clause |
| nvidia-cublas-cu12, nvidia-cudnn-cu12 (Windows, Whisper on the GPU) | CUDA libraries | NVIDIA Software License Agreement (proprietary) |
| anthropic | Claude API | Apache-2.0 |
| openai | OpenAI-compatible APIs | Apache-2.0 |
| fastapi | local API | MIT |
| uvicorn | local API server | BSD-3-Clause |
| websockets | local API events | BSD-3-Clause |
| opentelemetry-api | a dependency of fastapi's telemetry | Apache-2.0 |
| edge-tts | Microsoft's online voices (unofficial endpoint, see [PRIVACY.md](PRIVACY.md)) | LGPL-3.0-only AND MIT |
| huggingface_hub | model downloads | Apache-2.0 |

The LGPL packages (soxr, pynput, edge-tts) are used unmodified as separately installed libraries.

## Node.js packages (overlay app)

| Package | Used for | License |
|---|---|---|
| electron | the app (includes Chromium and Node.js, each with its own notices in the Electron download) | MIT |
| uiohook-napi (macOS) | the held keys through the app | MIT; the libuiohook in it LGPL-3.0-or-later |
| electron-builder, typescript, @types/node (development only) | building and type checks | MIT, Apache-2.0, MIT |

## Speech models (downloaded by `airvibe setup`)

| Model | Engine | License |
|---|---|---|
| [Qwen/Qwen3-ASR-1.7B](https://huggingface.co/Qwen/Qwen3-ASR-1.7B), [Qwen/Qwen3-ASR-0.6B](https://huggingface.co/Qwen/Qwen3-ASR-0.6B) | `qwen3_asr_gpu` | Apache-2.0 |
| [FunAudioLLM/Fun-ASR-Nano-2512](https://huggingface.co/FunAudioLLM/Fun-ASR-Nano-2512) and its sherpa-onnx conversion | `funasr_nano_gpu`, `funasr_nano` | the FunASR model license on the model card |
| SenseVoice-Small ([FunAudioLLM/SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall)), sherpa-onnx conversion | `sense_voice` | FunASR model license (`license: other`, see the model card) |
| Whisper large-v3-turbo and small (faster-whisper conversions) | `whisper` | MIT |

Read a model's card before commercial use: some model licenses add conditions to the code licenses above.

## Bundled files

| File | What | License |
|---|---|---|
| `engine/airvibe/assets/selftest.flac` | 11 s of J. F. Kennedy's 1961 inaugural address, for `airvibe selftest` | public domain (US government work) |
| `engine/airvibe/assets/silero_vad_v6.onnx` | [Silero VAD](https://github.com/snakers4/silero-vad) v6, voice activity (the file faster-whisper 1.2 ships) | MIT, Copyright (c) 2020-present Silero Team |

The Windows setup program (`AirVibe-Setup-<version>.exe`) also contains:

| Part | License |
|---|---|
| Electron, with Chromium, Node.js and FFmpeg | MIT; BSD and others; FFmpeg LGPL-2.1-or-later (built without its GPL parts) |
| Microsoft's DirectX files that come with Electron | Microsoft's redistribution terms |
| [uv](https://github.com/astral-sh/uv), which brings Python and the engine's packages on the first start | MIT OR Apache-2.0 |
| NSIS and the plugins UAC and WinShell | zlib/libpng; WinShell is freeware |
| the NSIS plugins [StdUtils](https://github.com/lordmulder/stdutils) and [nsis7z](https://nsis.sourceforge.io/Nsis7z_plug-in), unmodified | LGPL-2.1-or-later |

An installed app has the license texts of these in `resources\licenses`, and Electron's in its own folder.

Silero VAD's license:

```text
MIT License

Copyright (c) 2020-present Silero Team

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
