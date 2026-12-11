**English** · [简体中文](../zh-CN/engines.md) · [日本語](../ja/engines.md)

# Speech engine by computer

Speech recognition runs on your own computer; audio never leaves it. The installer picks the engine from your
RAM, your GPU and its memory, your CPU and the languages you speak (`--languages zh,ja,en`; `mixed` is short for
those three); `--engine` picks it by hand. The memory each one takes: README, "Computer requirements".

## What each computer runs

The installer picks SenseVoice-Small (CPU) everywhere; these are the most accurate engines each computer runs, to
pick in the setup window or settings (a GPU engine downloads PyTorch, about 4.5 GB).

| Your computer | mixed (default) | zh | ja | en |
|---|---|---|---|---|
| NVIDIA GPU with 8 GB or more, 16 GB of RAM | Qwen3-ASR-1.7B | Qwen3-ASR-1.7B | Fun-ASR-Nano | Whisper large-v3-turbo |
| NVIDIA GPU with 4 to 7 GB, 16 GB of RAM | Qwen3-ASR-0.6B | Qwen3-ASR-0.6B | Qwen3-ASR-0.6B | Whisper large-v3-turbo |
| No usable GPU, more than 8 GB of RAM, 8 CPU threads or more | Fun-ASR-Nano (ONNX, CPU) | same | same | same |
| No usable GPU and fewer than 8 CPU threads, or 8 GB of RAM | SenseVoice-Small (CPU) | same | same | same |
| Mac (Apple Silicon or Intel) | the two CPU rows above | | | |

"Mixed" means Chinese, Japanese and English, also in one sentence: how many developers talk.

## Measured

On one PC (RTX 5070 Ti, Core i5-13600KF), 50 clips (zh 11, ja 13, en 6, mixed 20). CPU rows with the GPU hidden
and 4 threads, close to a thin laptop. Error rates per character (per word for English), lower is better.

| Engine | Runs on | zh | ja | en | mixed | Per command |
|---|---|---|---|---|---|---|
| Qwen3-ASR-1.7B | GPU | 1.9 % | 8.5 % | 5.0 % | **6.8 %** | 0.9 s |
| Qwen3-ASR-0.6B | GPU | 2.9 % | 8.9 % | 5.0 % | 10.1 % | 1.0 s |
| Fun-ASR-Nano | GPU | 3.4 % | **6.8 %** | 0.0 % | 13.0 % | 0.5 s |
| Whisper large-v3-turbo | GPU | 10.6 % | 8.2 % | **0.0 %** | 9.3 % | 0.3 s |
| Fun-ASR-Nano, ONNX int8 | CPU | **1.9 %** | **6.0 %** | **0.0 %** | 14.5 % | 0.8 s |
| SenseVoice-Small, ONNX int8 | CPU | 3.9 % | 6.3 % | 3.3 % | 18.6 % | 0.1 s |
| Whisper large-v3-turbo | CPU | 11.1 % | 8.5 % | 0.0 % | 9.0 % | 11.9 s |

The English set is small: differences of a point or two are noise.

## How to choose

- **Mixed speech**: Qwen3-ASR-1.7B on a GPU; the 0.6B model keeps most of it in 2 GB of GPU memory.
- **Japanese only**: Fun-ASR-Nano, the most accurate and twice as fast.
- **English only**: Whisper large-v3-turbo, the fastest.
- **No GPU, or a Mac**: Fun-ASR-Nano (ONNX) is as accurate on one language as the GPU models, about 1 s per
  command; SenseVoice answers in 0.1 s and is a little less accurate, clearly so on mixed sentences.

Change it later: `airvibe setup --stt sense_voice --download` (or in the settings window: Models).
