[English](../en/setup.md) · **简体中文** · [日本語](../ja/setup.md)

# 安装 AirVibe

## 用安装程序

**Windows**：从 [Releases](https://github.com/VincentBibuba/AirVibe/releases) 下载 `AirVibe-Setup-<版本>.exe` 并双击。
依次是：欢迎页、安装位置（默认 `%LOCALAPPDATA%\Programs\AirVibe`，不需要管理员权限）、**选项**（语音模型和 Python 的数据文件夹，
0.7 到 12 GB，C 盘空间不多时会建议其他盘；桌面和开始菜单快捷方式；开机启动）、完成（立即启动 AirVibe）。第一次启动会打开设置窗口：
你的语言、语音识别引擎（标出推荐的那个，并写明大小和适合的电脑）、后台下载、按键、编程 agent 和麦克风测试。以后都可以在设置窗口里改。

这个文件没有签名：Windows 提示「Windows 已保护你的电脑」时，点 **更多信息**，再点 **仍要运行**。文件的 SHA-256 写在
[README](../../README.zh-CN.md#下载-windows-版) 里。

**macOS**（预览版）：`.dmg` 还没有发布，在那之前请[从源码安装](macos.md)。发布后是这样用：打开 `.dmg`，把 AirVibe 拖进「应用程序」，在那里右键它选 **打开**（只需一次；macOS 15：系统设置 > 隐私与安全性 >
**仍要打开**）。第一次启动会走同样的设置，另外请求辅助功能权限并询问是否「登录时打开」。

## 静默安装（脚本和 agent 用）

每个页面都有对应的参数，脚本或 AI agent 可以不弹窗口地安装：

```powershell
AirVibe-Setup-0.1.0.exe /S /SETUP /ENGINE=auto /LANGS=zh,en /AGENT=claude /DATADIR="D:\AirVibe"
```

| 参数 | 作用 |
|---|---|
| `/S` | 静默安装：不显示页面，用默认值或下面的参数 |
| `/DATADIR="D:\AirVibe"` | 数据文件夹（语音模型、Python、设置）；如果这个文件夹里已经有别的文件，会在里面新建 `AirVibe` 文件夹来放 |
| `/NODESKTOP`、`/NOSTARTMENU` | 不建桌面或开始菜单快捷方式 |
| `/AUTOSTART` | 开机自动启动 |
| `/SETUP` | 同时把语音引擎装好（不弹窗口）：Python、依赖包、模型、自检；结果看退出码和 `<数据文件夹>\install-result.json` |
| `/LANGS=zh,en` `/ENGINE=auto` `/KEYS=auto` `/AGENT=auto` `/WORKDIR="D:\code\app"` `/CHINA` `/NOMODEL` | 配合 `/SETUP`：语言、引擎、按键、agent、agent 的项目文件夹（默认 Documents\AirVibe）、中国大陆镜像、暂不下载模型 |
| `/RUN` | 装完后启动 AirVibe |
| `/D=C:\Apps\AirVibe` | 安装位置（放在最后，不加引号） |

## 让你的 AI 来装

在 Claude Code、Codex、GitHub Copilot、Cursor 或任何能用终端的编程 agent 里说：

```text
Install AirVibe https://github.com/VincentBibuba/AirVibe
```

agent 会按 [INSTALL_FOR_AI.md](../../INSTALL_FOR_AI.md) 做：先看你的电脑，一次问清（你说哪些语言、让 AirVibe 驱动哪个
agent、按住哪个键），然后安装，最后用 `airvibe doctor` 和 `airvibe selftest` 检查。凡是要花钱、要登录或要管理员权限的事，它都会先问你，
也不会向你要 API key。

## 在 Windows 上手动安装

```powershell
git clone https://github.com/VincentBibuba/AirVibe.git AirVibe
cd AirVibe
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

安装程序会检查电脑，通过 [uv](https://docs.astral.sh/uv/) 装好 Python、引擎和适合你显卡的语音模型，问一次要按住哪些键，接上找到的第一个编程
agent，装好浮窗应用（需要 Node.js 18+），最后运行 `airvibe doctor`。之后双击 **AirVibe** 快捷方式即可（AirVibe.cmd 也能启动，但会闪一下命令行窗口）。

## 在 macOS 上手动安装

Mac 版是预览版：目前只在一台真机上跑过（iMac M1，8 GB，macOS 14.5），没有试麦克风、真实按键和粘贴（[macOS](macos.md)）。

```sh
git clone https://github.com/VincentBibuba/AirVibe.git AirVibe
cd AirVibe
bash install.sh --yes
```

它会装好引擎和 CPU 语音模型；装了 Node.js 18+ 时也装浮窗应用，并写出 **AirVibe.command**。双击它，再在「辅助功能」里允许这个应用（见
[macOS](macos.md)）。

## 选项

| 选项（`install.ps1` / `install.sh`） | `setup.ps1` | 作用 |
|---|---|---|
| `--languages zh`（`ja`、`en`，默认 `mixed`） | `-Languages zh` | 选最适合这种语言的语音引擎（[引擎](engines.md)） |
| `--backend codex` | `-Agent codex` | 接哪个 agent（[agent](agents.md)） |
| `--keys mouse` | `-Keys mouse` | 按住哪些键（[按键](keys.md)） |
| `--data-dir D:\AirVibe` | `-DataDir D:\AirVibe` | 设置、模型和缓存放到别的盘 |
| `--china` | `-China` | 使用中国大陆能访问的镜像 |
| `--dry-run` | | 只显示计划，不做任何改动 |

## 在中国大陆

`--china`（或 `setup.ps1 -China`）会让语音模型走 hf-mirror.com，Python 包走清华 PyPI 镜像，Python 和 Electron 走
npmmirror。PyTorch 的 CUDA 包仍从 download.pytorch.org 下载（约 3 GB）。

## 更新和卸载

用安装程序装的：直接运行新版安装程序覆盖即可（设置、学到的词和模型都会保留）。卸载在「设置 > 应用 > AirVibe > 卸载」，
会问你要不要同时删除数据文件夹（选「否」会保留，以后重装可以直接用）。静默卸载：
`"%LOCALAPPDATA%\Programs\AirVibe\Uninstall AirVibe.exe" /S`（加 `/DELETEDATA` 同时删除 AirVibe 在数据文件夹里建的东西，你自己放的文件会保留）。macOS：把 AirVibe 从
「应用程序」拖到废纸篓，再删除 `~/Library/Application Support/AirVibe`。

从源码装的（clone 或 ZIP）：

更新：

- 用 git 克隆的：`git pull`，再运行一次同样的安装命令。设置、学到的词和模型都会保留。
- 下载 ZIP 的：下载新的 ZIP，解压覆盖旧文件夹（或解压到旁边），在里面再运行一次安装命令。

卸载：先退出 AirVibe（托盘 › **退出 AirVibe**），然后在 AirVibe 文件夹里：

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1 --dry-run    # 先看会删哪些
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1               # 删除（会问一次）
```

macOS 或 Linux 上：先 `bash uninstall.sh --dry-run`，再 `bash uninstall.sh`。加 `--keep-data` 保留设置和学到的词，加 `--models`
连 Hugging Face 缓存里的语音模型一起删。

| 内容 | 位置 | 卸载脚本会删吗 |
|---|---|---|
| 设置、学到的词、听写记录、CPU 语音模型 | 数据文件夹：`%LOCALAPPDATA%\AirVibe`、`~/Library/Application Support/AirVibe`，或你的 `--data-dir` | 删（`--keep-data` 时不删） |
| 应用自己的设置（窗口大小） | `%APPDATA%\airvibe`、`~/Library/Application Support/airvibe` | 删 |
| 「开机自动启动」 | 用户 Run 注册表里启动本文件夹应用的那一项 | 删 |
| 给 agent 装的 AirVibe skill | `~/.claude/skills/airvibe`、`~/.agents/skills/airvibe`（只删 AirVibe 装的） | 删 |
| 引擎的 Python 包、应用的 Electron | AirVibe 文件夹里的 `engine/.venv`、`app/node_modules` | 删 |
| 显卡语音模型（Qwen3-ASR、Fun-ASR-Nano、Whisper） | Hugging Face 缓存，`%USERPROFILE%\.cache\huggingface` 或 `HF_HOME` | 只在加 `--models` 时删（别的工具可能也在用） |
| uv、它装的 Python、它的缓存 | `%USERPROFILE%\.local\bin\uv.exe`、`uv python dir`、`uv cache dir` | 不删：`uv cache clean`、`uv python uninstall --all`，没有别的程序用就删掉 uv |
| 并行会话的 worktree | 你自己 git 仓库里的 `vibe-2`、`vibe-3`… | 不删：`git worktree list`，再 `git worktree remove vibe-2` |
| AirVibe 文件夹本身 | 你克隆或解压的位置 | 不删：最后自己删掉 |

`--yes` 会改什么：加了 `--yes` 安装脚本什么都不问。没有 uv 时会把 uv 装进你的用户目录，uv 的安装程序会把 `~/.local/bin`
（Windows 上是 `%USERPROFILE%\.local\bin`）永久加进你的 PATH。不会装到系统里，也不用管理员权限；Node.js 只有加了 `--install-node`、
你同意之后才装。
