# 隐私

[English](PRIVACY.md) · **简体中文** · [日本語](PRIVACY.ja.md)

AirVibe 在你自己的电脑上运行。没有 AirVibe 的服务器、账号，也不收集使用数据。

## 留在你电脑上的

- **音频。** 只有按住按键时（或打开了麦克风常开时）才录音，由本地模型转成文字。音频不保存，除非你在 `[vibe]` 里设了
  `keep_audio = true`（那样每条指令的音频和文字会存到 `<数据文件夹>\vibe_audio`）。
- **键盘钩子。** 为了知道你按了说话键和听写键，AirVibe 运行时会监听键盘（Windows 上是全局键盘钩子，Mac 上靠「辅助功能」权限）。
  它只对你设置的键有反应，不记录、不保存其他按键。
- **你听写过的内容。** 数据文件夹里的 `dictation_log.jsonl`：每次听写听到了什么、打出了什么、在哪个程序和窗口标题，条数不设上限。
  不含光标附近的文字。用 **`airvibe config clear-dictation-log`** 清空，或直接删掉这个文件。
- **学到的词。** `vocabulary.json`：只有「绘画 -> 会话」这样的词对。
- **会话。** `vibe_sessions.json`、`vibe_state.json`：跑过哪些 agent 会话、各自的第一条指令，重启后能接着用。「撤销」用的文件备份在
  `<数据文件夹>\undo`。
- **agent 自己的会话记录。** 各个 agent 照常在自己的地方保存每次会话（Claude Code 在 `~/.claude/projects`，Codex 在
  `~/.codex/sessions` 等）；AirVibe 读 Claude Code 的记录来接着之前的会话，不复制。要删请用 agent 自己的方式。
- **引擎的 API** 只监听 127.0.0.1，并且需要每次安装各自的令牌（`api-token`）。

数据文件夹是 `%LOCALAPPDATA%\AirVibe`（Windows）、`~/Library/Application Support/AirVibe`（macOS），
除非你设了 `AIRVIBE_DATA`；`airvibe config path` 会打印出来。删掉它就删掉了全部（[卸载](docs/zh-CN/setup.md#更新和卸载)）。

## 会离开你电脑的，以及发给谁

| 内容 | 发给 | 什么时候 |
|---|---|---|
| 你说的指令（文字）和你附上的截图 | 你用的编程 agent（Claude Code 是 Anthropic，Codex 是 OpenAI，Gemini、Antigravity 是 Google，或者 Orca / T3 Code 里跑的那个） | 你下指令时 |
| 听写的文字、程序和窗口标题、光标前最多 600 字和后 200 字（以及选中的文字）、你的热词 | `[[roles.fast]]` 里的整理模型（你的 Claude Code 套餐，或你设了 key 的 API） | 每次听写；整理关掉或打开「原样输入」时不发 |
| 选中的文字和你的要求 | 同一个模型 | 用语音改写选中文字时 |
| 朗读的内容：对话模式下 agent 的回复，以及打开播报时的摘要、问题和确认 | 微软的在线语音服务（通过 edge-tts） | 只在这两个开着时（默认都关）；`talk_tts = "windows"` 从不联网，没网时改用 Windows 的声音 |
| 模型下载 | Hugging Face（或你设的镜像） | 安装时一次 |

**光标附近的文字** 通过 Windows UI Automation 读取，从不读密码框。读不到的终端和输入框，就不带上下文直接听写。光标附近仍可能有
机密（打开的 `.env` 文件里的 API key、终端里的令牌）：在这类内容旁边听写前，打开 **原样输入**，或执行
`airvibe config set vibe.dictate_context false`。

**edge-tts** 是一个社区软件包，用的是 Microsoft Edge「大声朗读」功能的接口。它不是微软公开、有文档的正式 API：可能会变或停用，
使用它受微软的条款约束，而不是和你签的合同。选 Windows 自带的声音（`talk_tts = "windows"`，或 设置 › 播报与提示音），朗读的文字就留在
你的电脑上。

## 各 agent 自己的条款

每家 agent 服务都有自己的数据政策（比如有些 API 的免费档可能会用你的提示词改进模型）。AirVibe 不会改变你和它们之间的约定。
