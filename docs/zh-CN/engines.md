[English](../en/engines.md) · **简体中文** · [日本語](../ja/engines.md)

# 按电脑选语音引擎

语音识别在你自己的电脑上运行，音频不会离开它。安装程序根据你的内存、显卡和显存、CPU 和你说的语言（`--languages zh,ja,en`；
`mixed` 是这三种的简写）选引擎；也可以用 `--engine` 手动指定。各引擎占多少内存：见 README 的「电脑配置要求」。

## 各电脑能跑什么

安装程序在所有电脑上都选 SenseVoice-Small（CPU）；下表是各电脑能跑的最准的引擎，可在设置向导或设置里选（显卡引擎要下载 PyTorch，约 4.5 GB）。

| 你的电脑 | mixed（默认） | zh | ja | en |
|---|---|---|---|---|
| NVIDIA 显卡 8 GB 以上，16 GB 内存 | Qwen3-ASR-1.7B | Qwen3-ASR-1.7B | Fun-ASR-Nano | Whisper large-v3-turbo |
| NVIDIA 显卡 4 到 7 GB，16 GB 内存 | Qwen3-ASR-0.6B | Qwen3-ASR-0.6B | Qwen3-ASR-0.6B | Whisper large-v3-turbo |
| 没有能用的显卡，内存超过 8 GB，CPU 8 线程以上 | Fun-ASR-Nano（ONNX，CPU） | 同左 | 同左 | 同左 |
| 没有能用的显卡且 CPU 少于 8 线程，或 8 GB 内存 | SenseVoice-Small（CPU） | 同左 | 同左 | 同左 |
| Mac（Apple 芯片或 Intel） | 上面两行 CPU 的选法 | | | |

「mixed」指中文、日文、英文，也包括一句话里混着说：很多开发者就是这么说话的。

## 实测

在一台电脑上测（RTX 5070 Ti，Core i5-13600KF），共 50 段（中文 11、日文 13、英文 6、混说 20）。CPU 各行隐藏了显卡、用 4 线程，接近
轻薄本。错误率按字计（英文按词），越低越好。

| 引擎 | 运行在 | 中文 | 日文 | 英文 | 混说 | 每条指令 |
|---|---|---|---|---|---|---|
| Qwen3-ASR-1.7B | GPU | 1.9 % | 8.5 % | 5.0 % | **6.8 %** | 0.9 秒 |
| Qwen3-ASR-0.6B | GPU | 2.9 % | 8.9 % | 5.0 % | 10.1 % | 1.0 秒 |
| Fun-ASR-Nano | GPU | 3.4 % | **6.8 %** | 0.0 % | 13.0 % | 0.5 秒 |
| Whisper large-v3-turbo | GPU | 10.6 % | 8.2 % | **0.0 %** | 9.3 % | 0.3 秒 |
| Fun-ASR-Nano，ONNX int8 | CPU | **1.9 %** | **6.0 %** | **0.0 %** | 14.5 % | 0.8 秒 |
| SenseVoice-Small，ONNX int8 | CPU | 3.9 % | 6.3 % | 3.3 % | 18.6 % | 0.1 秒 |
| Whisper large-v3-turbo | CPU | 11.1 % | 8.5 % | 0.0 % | 9.0 % | 11.9 秒 |

英文样本很少：差一两个百分点算误差。

## 怎么选

- **混着说**：有显卡用 Qwen3-ASR-1.7B；0.6B 模型只用 2 GB 显存，准确率保留大半。
- **只说日文**：Fun-ASR-Nano，最准，速度也快一倍。
- **只说英文**：Whisper large-v3-turbo，最快。
- **没有显卡，或用 Mac**：Fun-ASR-Nano（ONNX）在单一语言上和显卡模型一样准，每条指令约 1 秒；SenseVoice 0.1 秒出结果，准确率稍低，
  混说时差得明显。

之后要换：`airvibe setup --stt sense_voice --download`（或在设置窗口的「模型与识别」里改）。
