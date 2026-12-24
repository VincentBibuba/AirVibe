# AirVibe

[English](README.md) · **简体中文** · [日本語](README.ja.md)

手上的事不用停，也能管着一群 AI 干活。

派活，看进度，它来问，你回一句。整个过程不用离开正在用的窗口。

![演示：按住说话键一口气说了两件事，两个 agent 分头去做，手上的文章接着写；其中一个来问，回一句「一号，选第三个」，两件都做完了](docs/images/demo-zh-CN.gif)

真实运行的录屏，标着 x4、x8 的地方是快放。[带声音的完整画面](docs/images/demo-zh-CN.mp4)（mp4，0.9 MB）。

- **每个任务做到哪了，看浮窗就行。** 浮窗一直在最前面，一个任务一行：工作中、等你回答、完成还是出错。不用来回切窗口。
- **按住一个键，说一句话就把活派出去。** 「给备忘录应用加一个删除命令，再把出错的日期测试修好」：两件互不相干的事，会交给两个 agent 同时做，最后汇总给你，也可以读出来。光标和焦点还在你原来的窗口里。
- **agent 拿不准、要你定的时候，问题会出现在浮窗上。** 回一句「1号，选第三个」，或者用自己的话说，它就接着干。

agent 由 AirVibe 自己启动：Claude Code、Codex、Antigravity 或 DSH（DeepSeek Harness）。支持 Windows，macOS 是预览版。Gemini CLI、Orca、T3 Code 也能用，但有限制（[agent](docs/zh-CN/agents.md)）。

> 状态：早期预览版。个人项目，尽力维护：欢迎提 [issue](https://github.com/VincentBibuba/AirVibe/issues)，回复可能要等一阵。

![浮窗：状态、原样输入、播报、截图、设置、控制台；下面是指令输入框和说话、常开、对话按钮](docs/images/overlay-zh-CN.png)

**现在还做不到的**

- 你自己在终端或编辑器里开的 Claude Code、Codex，浮窗看不到。
- Claude Code 用 `manual` 权限模式时，被拦下的操作会显示出来，但嘴上说「允许」不管用，要去改权限模式。
- 用 T3 Code 时，提问和授权要到 T3 Code 里处理。
- 在 git 仓库里，从第二个任务起，agent 在自己的副本（worktree）里改，改完由你在控制台合并。

## 另外还有

- **听写进任何窗口。** 按住听写键说话，松开：文字打到光标所在处（编辑器、终端、agent 的输入框）。会先用快速模型整理一遍（去掉口头禅，「三个，不对，四个」变成「四个」）；打开「原样输入」就按听到的原样输入。
- **中文、日文、英文，一句话里混着说也行。** 语音识别在你自己的电脑上运行；安装程序根据你的显卡和你说的语言选模型。你改正过的词它会记住。
- **对话模式。** 回复用口语读出来，读完 AirVibe 接着听你回答。
- **应用说你的语言**：中文（简体或繁体）、日文或英文。

**两本说明书。** [给用户](docs/zh-CN/user-guide.md)：浮窗和设置窗口怎么用，不用敲命令。[给 agent](AGENT_GUIDE.md)：你的 AI agent 读它，就能帮你检查、调整、修好或改造 AirVibe。

## 下载 Windows 版

**[AirVibe-Setup-0.1.1.exe](https://github.com/VincentBibuba/AirVibe/releases/download/v0.1.1/AirVibe-Setup-0.1.1.exe)**（115 MB，Windows 10/11 64 位；[全部版本](https://github.com/VincentBibuba/AirVibe/releases)）。免费，不需要管理员权限，也不用先装 Git 或 Node.js。
第一次启动会问几个问题，然后下载 Python、语音模型和需要的依赖包（装好约占 0.6 GB）。

**这个文件没有签名**，因为签名证书每年都要花钱。所以 Windows 会提醒：蓝色窗口写着「Windows 已保护你的电脑」，发布者显示为未知。
点 **更多信息**，再点 **仍要运行**。在那之前浏览器也可能提示这个文件不常被下载，选择保留即可（Edge：**…** > **保留** > **显示更多** > **仍然保留**）。
有些 Windows 11 电脑开着「智能应用控制」，
这时 Windows 可能直接拦下，没有继续的按钮：请改用源码安装。

想确认拿到的就是这里发布的文件，在下载文件夹里用 PowerShell 运行下面这行，对比结果：

```powershell
Get-FileHash .\AirVibe-Setup-0.1.1.exe
# SHA-256: c27a3991ed6c2246b1eba0392d106dab9c9be2821b641eb7e09a1a4251672c16
```

每一页问什么、怎么不弹窗口安装：[安装](docs/zh-CN/setup.md)。

## 从源码安装

**Windows 10/11**（PowerShell；需要 [Git](https://git-scm.com/download/win)，浮窗应用还需要 [Node.js](https://nodejs.org/) 18+）：

```powershell
git clone https://github.com/VincentBibuba/AirVibe.git AirVibe
cd AirVibe
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

它会检查电脑，用 [uv](https://docs.astral.sh/uv/) 装好 Python、引擎和适合你显卡的语音模型，问一次你想按住哪些键，接上找到的第一个编程 agent，
装好浮窗应用，最后做一次检查。不需要管理员权限。装完双击文件夹里的 **AirVibe** 快捷方式（AirVibe.cmd 也能启动，但会闪一下命令行窗口）。

**macOS（预览版，目前只在一台真机上跑过）**：先装 Node.js 18+，同样克隆，然后 `bash install.sh --yes`，双击 **AirVibe.command**，在辅助功能里允许这个应用
（[macOS](docs/zh-CN/macos.md)）。

选项、中国大陆镜像、更新和卸载：[安装](docs/zh-CN/setup.md)。

## 让你的 AI 来装

在 Claude Code 或 Codex 里说：

```text
Install AirVibe https://github.com/VincentBibuba/AirVibe
```

agent 会按 [INSTALL_FOR_AI.md](INSTALL_FOR_AI.md) 做：先看你的电脑，一次问清（你的语言、让 AirVibe 驱动哪个 agent、按住哪个键），
然后从源码安装，并检查结果（包括引擎自检）。凡是要花钱、要登录或要管理员权限的事，它都会先问你。

## 使用

| 按键或说法 | 结果 |
|---|---|
| 按住**说话键** | 给 agent 的指令 |
| 按住**听写键** | 听写进当前窗口 |
| 「2号，…」/「新开一个会话，…」/「输入：…」/「撤销上一步」 | 指定会话、新会话、打字、撤销（[agent](docs/zh-CN/agents.md)） |
| Ctrl+Alt+O（Cmd+Option+O） | 控制台：每个会话的步骤和工具调用 |
| 浮窗上的 ⚙ 按钮 | 设置：所有开关，带搜索框 |

按键由安装程序选，装完时会告诉你。没装中文输入法时，右 Shift 说话、右 Ctrl 听写；装了中文输入法（输入法用 Shift 切换中/英），
右 Ctrl 是跟 agent 说话的键，听写时话前面说「输入：」，也可以在设置窗口里另设一个听写键。Mac 上右 Option 说话、右 Command 听写。
哪些键适合你的电脑、为什么：[按键](docs/zh-CN/keys.md)。API key 只从环境变量读取。

## 安全

语音可能听错；而且默认情况下 agent 自己决定改哪些文件、跑哪些命令（权限模式 `auto`）。agent 干活时看一眼浮窗或控制台，
在 git 仓库里用 agent，改坏了能退回；说「撤销上一步」能把上一步改的文件还原。只有 Claude Code 用编辑工具改的文件能撤销，agent
跑命令行改的文件靠语音撤销不了，要用 git 退回（`git diff`、`git restore`）。想管得紧一点，就在 设置 › Vibe › 权限模式 里选
`acceptEdits`（能改文件，大多数命令会被拦下）、`manual`（改文件和大多数命令都拦下并告诉你，目前还不能用语音放行）或 `plan`（只做计划）。

## 按电脑选语音引擎

安装程序**在每台电脑上都选 CPU 上的 SenseVoice-Small**：只有一个 0.24 GB 的模型、不装 PyTorch，所以装得小（它不认识的语言，
也就是中、日、英、韩以外的，用 Whisper small）。有 NVIDIA 显卡的话，显卡引擎更准，尤其是一句话里来回换语言时，但要下载 PyTorch
（约 4.5 GB）：需要的话在设置向导里选，或以后在设置里换。各电脑能跑的引擎：

| 你的电脑 | 能跑的最准的引擎 |
|---|---|
| NVIDIA 显卡 8 GB 以上，16 GB 内存 | Qwen3-ASR-1.7B（只说日文用 Fun-ASR-Nano，只说英文用 Whisper） |
| NVIDIA 显卡 4 到 7 GB，16 GB 内存 | Qwen3-ASR-0.6B（只说英文用 Whisper） |
| 没有 NVIDIA 显卡（或用 Mac），内存超过 8 GB | CPU 上的 Fun-ASR-Nano（ONNX）；CPU 少于 8 线程时用 SenseVoice-Small |
| 8 GB 内存 | CPU 上的 SenseVoice-Small，只加载这一个模型 |

实测的错误率和速度：[引擎](docs/zh-CN/engines.md)。

## 电脑配置要求

使用 5 分钟期间 AirVibe 占用多少，用 `bench/footprint.py` 在 4 个 CPU 核上实测：引擎连同语音模型，加上悬浮窗 app。
AirVibe 给别的程序留出约 5.5 GB：Windows（8 GB 笔记本上约 3 GB，[Notebookcheck](https://www.notebookcheck.net/Microsoft-to-optimize-Windows-11-for-PCs-with-8GB-of-RAM.1357708.0.html)）、你同时开着的其他应用，比如 Teams（约 2 GB，[Windows Latest](https://www.windowslatest.com/2026/06/11/microsoft-claims-ms-teams-is-more-responsive-now-but-it-still-eats-your-pcs-ram-doing-nothing/)；Zoom 1 到 1.5 GB，[Zoom](https://developers.zoom.us/docs/video-sdk/system-requirements/)）和浏览器（约 1 GB）。

| | 电脑 | 语音引擎 | AirVibe 占内存 | 显存 | 使用中 CPU（4 核） |
|---|---|---|---|---|---|
| 最低 | 8 GB 内存，4 核，无显卡（5.5 GB 起也能用，会提示内存紧） | SenseVoice-Small | 1.0 GB | 不用 | 9.9 %（空闲 0.3 %） |
| 无显卡 | 16 GB 内存，8 线程以上 | Fun-ASR-Nano（ONNX） | 1.9 GB | 不用 | 29.5 %（空闲 0.3 %） |
| 笔记本显卡 | 16 GB 内存，NVIDIA 显卡 4 到 7 GB | Qwen3-ASR-0.6B | 约 3.4 GB * | 1.8 GB * | 语音引擎 7.2 % * |
| 推荐 | 16 GB 内存，NVIDIA 显卡 8 GB 以上 | Qwen3-ASR-1.7B | 约 5.6 GB * | 4.4 GB * | 语音引擎 7.2 % * |
| 不支持 | 内存不到 5.5 GB（如 4 GB 的电脑） | 无 | Windows 和其他应用已经占满 | | |

\* 在 RTX 5070 Ti 上单独测语音引擎；内存加上了上面几行里悬浮窗 app 和引擎其余部分的用量（0.6 GB）。显存是 PyTorch 预留的量，CUDA 运行时还要多占一点。启动时内存不够、或运行中内存用完时，
AirVibe 本次改用更小的语音引擎并提示你，语音不会丢。`airvibe doctor` 会说配置的引擎是否适合这台电脑，设置窗口也会标出推荐的引擎。

### 下载量和磁盘占用

安装时下载 Python（25 到 50 MB）、引擎的程序包（77 MB）、SenseVoice-Small（0.24 GB）和浮窗应用用的 Electron。数据文件夹约占 0.6 GB。如果选了显卡引擎，还要加上 PyTorch（磁盘上约 4.5 GB）和它的模型（1.9 到 4.7 GB）。

## 平台

| | Windows 10/11 | macOS | Linux |
|---|---|---|---|
| 引擎、agent、`airvibe doctor`、`airvibe selftest` | 能 | 能（CI，Apple 芯片） | 能（CI） |
| 麦克风 | 能 | 能（未在真 Mac 上试过） | 能（需要 libportaudio2） |
| 按住说话键和听写键、打字进窗口 | 能 | 能，需要「辅助功能」权限（未在真 Mac 上试过） | 不能 |
| 浮窗应用 | 能 | 能（从源码安装） | 能运行，未测试 |
| 屏幕上下文（光标附近的文字、截图） | 能 | 不能（需要「屏幕录制」） | 不能 |
| 语音模型 | NVIDIA 显卡或 CPU | CPU | NVIDIA 显卡或 CPU |

## 隐私

哪些东西会离开你的电脑、哪些留在电脑上，列在 [PRIVACY.zh-CN.md](PRIVACY.zh-CN.md)：整理模型会看到听写的文字和光标附近的少量文字；
你的 agent 会看到你的指令；朗读的文字会发给微软的语音服务，除非你选 Windows 自带的声音。音频永远不会离开你的电脑。

## 文档

给用户：[使用说明](docs/zh-CN/user-guide.md) · [全部设置](docs/zh-CN/settings.md) ·
[安装](docs/zh-CN/setup.md) · [按键](docs/zh-CN/keys.md) · [语音引擎](docs/zh-CN/engines.md) ·
[agent](docs/zh-CN/agents.md) · [排查问题](docs/zh-CN/troubleshooting.md) · [macOS](docs/zh-CN/macos.md) ·
[隐私](PRIVACY.zh-CN.md)

给 agent（英文）：[AGENT_GUIDE.md](AGENT_GUIDE.md) · [让 AI 安装](INSTALL_FOR_AI.md) ·
[设置参考](docs/agent/settings-reference.md) · [参与开发](CONTRIBUTING.md) · [安全](SECURITY.md) ·
[更新记录](CHANGELOG.md) · [第三方许可](THIRD_PARTY_LICENSES.md)

## 许可证

Apache-2.0（见 [LICENSE](LICENSE) 和 [NOTICE](NOTICE)）。版权归 AirVibe contributors。
