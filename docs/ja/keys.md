[English](../en/keys.md) · [简体中文](../zh-CN/keys.md) · **日本語**

# どのキーを押すか

キーを押し続けるのは 2 つの用途です：**話す**（エージェントへの指示）と**音声入力**（カーソル位置への入力）。インストール時に一度
聞かれます。あとから変えるには：

```sh
airvibe setup --keys list      # この PC での選択肢。おすすめに印
airvibe setup --keys mouse     # 1 つを書き込む
airvibe doctor                 # キーが何とぶつかるか、それぞれの対処
```

（`airvibe` は Windows では `engine\.venv\Scripts\airvibe`、macOS では `engine/.venv/bin/airvibe` です。）

## Windows

| `--keys` | 話す | 音声入力 | 向いている環境 |
|---|---|---|---|
| `mouse` | F14 | 右 Ctrl | マウスのサイドボタン・フットペダル・マクロキーで F14 を送る。F14 に反応するものはほかにない |
| `keyboard` | 右 Shift | 右 Ctrl | どのキーボードでも。中国語 IME があると不向き（Shift で中/英が切り替わる） |
| `pause` | Pause | 右 Ctrl | フルサイズのキーボード |
| `one` | 右 Ctrl | 「入力して：…」と言う | キー 1 つ。中国語 IME があるときの既定 |

## macOS

Mac 版はプレビュー版です。実機で動かしたのはまだ 1 台（iMac M1、8 GB、macOS 14.5）で、マイク、本物のキー、貼り付けは試して
いません（[macOS](macos.md)）。

| `--keys` | 話す | 音声入力 | 向いている環境 |
|---|---|---|---|
| `keyboard` | 右 Option | 右 Command | どの Mac のキーボードでも。単独で押しても何も起きない |
| `mouse` | F14 | 右 Command | マウスのサイドボタンやマクロキーで F14 を送る |
| `one` | 右 Option | 「入力して：…」と言う | キー 1 つ |

Mac では、アクセシビリティでアプリを許可してからキーが使えます（[macOS](macos.md)）。

## このキーを選ぶ理由

AirVibe はキーを聞いているだけで止めないので、システム・IME・手前のアプリもそのキーに反応します：

| キー | ほかに起きること | 判断 |
|---|---|---|
| F13 … F24 | 何も起きない：キーボードにない | 最適。マウスやペダルから送る |
| 右 Ctrl（Windows） | 単独なら何も起きない | 普通の PC キーボードで一番 |
| 右 Option・右 Command（Mac） | 単独なら何も起きない。macOS の音声入力を Command 2 回押しにできる | Mac のキーボードで一番 |
| 右 Shift | 中国語 IME は Shift で中/英を切り替える。Windows は 8 秒押すとフィルターキーを出す | 中国語 IME がないときだけ |
| Alt（Windows） | 離すとメニューバーにフォーカスが移る。ヨーロッパ配列では AltGr | 選択肢にしない |
| Caps Lock | 大文字の切り替え。Mac では入力ソースの切り替え | 選択肢にしない |
| F1 … F12 | アプリが反応する（F5 で再読み込み、F12 で開発者ツール）。Mac ではメディアキー | 単独では使わない。Ctrl+F12 のような組み合わせなら可 |
| Fn / 地球儀キー、Control+Space（Mac） | 入力ソース・絵文字・音声入力の切り替え | 選択肢にしない |

`airvibe doctor` は、この PC の IME、フィルターキーのショートカット、動いているほかの音声入力ツール、ほかのアプリが先に取ったこのアプリの
ショートカットと照らし合わせます。

## マウスのサイドボタンを F14 に

マウス付属のソフトでボタンに **F14** を割り当て、`airvibe setup --keys mouse` を実行します：

- Logicool：Logi Options+ または G HUB › ボタン › キーボードショートカット › F14。
- Razer Synapse、SteelSeries GG、Corsair iCUE：ボタン › キーボード機能 › F14。
- Windows ならどのマウスでも：X-Mouse Button Control › ボタン › Simulated Keys › `{F14}`、「押している間」。

## このアプリのショートカット

| Windows | Mac | 内容 |
|---|---|---|
| Ctrl+Alt+O | Cmd+Option+O | コンソール |
| Ctrl+Alt+S | Cmd+Option+S | 画面の範囲を選び、次の指示と一緒に送る（今は Windows のみ） |
| Ctrl+Alt+H | Cmd+Option+H | オーバーレイの表示 / 非表示 |
| Ctrl+Alt+M | Cmd+Option+M | オーバーレイのクリック透過 |
| Ctrl+Alt+Shift+Space | Cmd+Option+Shift+Space | マイク常時オン（呼びかけ「Claude」） |
| Ctrl+F12 | Cmd+F12 | スクリーンショットを次の指示と一緒に送る（今は Windows のみ） |
