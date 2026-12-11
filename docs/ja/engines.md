[English](../en/engines.md) · [简体中文](../zh-CN/engines.md) · **日本語**

# PC ごとの音声エンジン

音声認識は自分の PC の上で動き、音声が外に出ることはありません。インストーラーはメモリ、GPU とその GPU メモリ、CPU、話す言語
（`--languages zh,ja,en`。`mixed` はこの 3 つの略）からエンジンを選びます。`--engine` で手動でも選べます。各エンジンのメモリ量は README の
「動作に必要な PC」にあります。

## PC ごとに動くもの

インストーラーはどの PC でも SenseVoice-Small（CPU）を選びます。下の表は各 PC で動くいちばん正確なエンジンで、セットアップ画面か設定で
選べます（GPU エンジンは PyTorch、約 4.5 GB をダウンロードします）。

| PC | mixed（既定） | zh | ja | en |
|---|---|---|---|---|
| NVIDIA GPU 8 GB 以上、メモリ 16 GB | Qwen3-ASR-1.7B | Qwen3-ASR-1.7B | Fun-ASR-Nano | Whisper large-v3-turbo |
| NVIDIA GPU 4〜7 GB、メモリ 16 GB | Qwen3-ASR-0.6B | Qwen3-ASR-0.6B | Qwen3-ASR-0.6B | Whisper large-v3-turbo |
| 使える GPU なし、メモリ 8 GB 超、CPU 8 スレッド以上 | Fun-ASR-Nano（ONNX、CPU） | 同上 | 同上 | 同上 |
| 使える GPU なしで CPU 8 スレッド未満、またはメモリ 8 GB | SenseVoice-Small（CPU） | 同上 | 同上 | 同上 |
| Mac（Apple シリコンまたは Intel） | 上の CPU の 2 行と同じ | | | |

「mixed」は中国語・日本語・英語で、1 文の中で混ざる場合も含みます。開発者の多くはそう話します。

## 実測

1 台の PC（RTX 5070 Ti、Core i5-13600KF）で 50 本（中国語 11、日本語 13、英語 6、混在 20）。CPU の行は GPU を隠し 4 スレッドで、薄型
ノートに近い条件です。誤り率は文字単位（英語は単語単位）で、低いほど良い値です。

| エンジン | 動く場所 | 中国語 | 日本語 | 英語 | 混在 | 1 指示あたり |
|---|---|---|---|---|---|---|
| Qwen3-ASR-1.7B | GPU | 1.9 % | 8.5 % | 5.0 % | **6.8 %** | 0.9 秒 |
| Qwen3-ASR-0.6B | GPU | 2.9 % | 8.9 % | 5.0 % | 10.1 % | 1.0 秒 |
| Fun-ASR-Nano | GPU | 3.4 % | **6.8 %** | 0.0 % | 13.0 % | 0.5 秒 |
| Whisper large-v3-turbo | GPU | 10.6 % | 8.2 % | **0.0 %** | 9.3 % | 0.3 秒 |
| Fun-ASR-Nano、ONNX int8 | CPU | **1.9 %** | **6.0 %** | **0.0 %** | 14.5 % | 0.8 秒 |
| SenseVoice-Small、ONNX int8 | CPU | 3.9 % | 6.3 % | 3.3 % | 18.6 % | 0.1 秒 |
| Whisper large-v3-turbo | CPU | 11.1 % | 8.5 % | 0.0 % | 9.0 % | 11.9 秒 |

英語のサンプルは少ないので、1〜2 ポイントの差は誤差です。

## 選び方

- **混ぜて話す**：GPU があれば Qwen3-ASR-1.7B。0.6B モデルなら GPU メモリ 2 GB で精度の大半を保てます。
- **日本語だけ**：Fun-ASR-Nano。一番正確で、速さも 2 倍です。
- **英語だけ**：Whisper large-v3-turbo。一番速いです。
- **GPU なし、または Mac**：Fun-ASR-Nano（ONNX）は 1 言語なら GPU のモデルと同じくらい正確で、1 指示あたり約 1 秒。SenseVoice は 0.1
  秒で返り、精度は少し下がります（混在の文でははっきり下がります）。

あとで変えるには：`airvibe setup --stt sense_voice --download`（または設定ウィンドウの「モデルと認識」）。
