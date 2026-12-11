[English](../en/troubleshooting.md) · **简体中文** · [日本語](../ja/troubleshooting.md)

# 排查问题

先运行 `airvibe doctor`（加 `--mic` 会从麦克风录 1.5 秒）和 `airvibe selftest`：doctor 每个问题给一个办法，selftest 不用麦克风就能启动引擎
并转写一段自带的录音。

## 安装

| 现象 | 办法 |
|---|---|
| `setup.ps1 cannot be loaded because running scripts is disabled` | 用 `powershell -ExecutionPolicy Bypass -File .\setup.ps1` 运行（不会永久改设置）。 |
| SmartScreen 或杀毒软件拦住了脚本 | 右键 > 属性 > 解除锁定。引擎用了键盘钩子和模拟按键（按住说话、听写），被拦时请放行 `engine\.venv\Scripts\python.exe`。 |
| 装了 `uv` 却提示「无法识别」 | 打开一个新终端（PATH 变了）。 |
| Python 或包下载不下来 | 在防火墙后或中国大陆：加 `--china`。 |
| `npm ci` 下载 Electron 失败 | `--china` 会设置 Electron 镜像；检查代理（`npm config get proxy`）。没有应用时引擎也能用。 |
| 没有 Node.js 或版本太旧 | 从 nodejs.org 装 Node.js 18+（LTS），打开新终端，再运行一次安装程序。 |

## 语音模型和显卡

| 现象 | 办法 |
|---|---|
| doctor：PyTorch 看不到 CUDA 显卡 | 加 `--reinstall` 再运行一次安装程序（Windows：`setup.ps1 -Reinstall`）。 |
| RTX 50 系列：「sm_120 is not compatible」 | `--reinstall` 会选 cu128 版本；如果 `nvidia-smi` 显示的 CUDA 较旧，先更新 NVIDIA 驱动。 |
| 没有显卡的电脑上文字晚好几秒才出 | `airvibe setup --stt sense_voice --download`（每条指令 0.1 秒，准确率稍低）。 |
| 其他应用卡顿或「out of memory」 | `airvibe setup --stt qwen3_asr_gpu --model Qwen/Qwen3-ASR-0.6B`，或用 Whisper（`--stt whisper`）。 |
| 模型下载中断 | 再运行一次（会续传）；在中国大陆请设置 `HF_ENDPOINT=https://hf-mirror.com`。 |

## 麦克风和按键

| 现象 | 办法 |
|---|---|
| doctor：没有默认麦克风 | Windows：设置 > 系统 > 声音 > 输入，以及 隐私 > 麦克风 > 允许桌面应用。Mac：系统设置 > 声音 > 输入，以及 隐私与安全性 > 麦克风。 |
| 按住右 Shift 时中/英来回切换 | 中文输入法用 Shift 切换：`airvibe setup --keys mouse` 或 `--keys one`。 |
| 弹出「筛选键」询问 | Windows：设置 > 辅助功能 > 键盘 > 筛选键：关掉它的快捷方式；或换一个键。 |
| 按键打开了开发者工具或刷新了页面 | 单独的 F1-F12 会传给前台应用：改用 F13-F24 或组合键（[按键](keys.md)）。 |
| 某个应用里打不进字 | 有些应用拒绝模拟按键（部分全屏应用、以管理员身份运行的应用）。在 Mac 上请在「辅助功能」里允许本应用。 |
| 人名之类总是认错 | 加进 `[vibe] hotwords`；把打出来的词改正一两次，AirVibe 就会记住。 |
| AI 整理改掉了你的意思 | 打开「原样输入」（浮窗、托盘或控制台）。 |

## agent

| 现象 | 办法 |
|---|---|
| 找不到 Claude Code 或没登录 | `npm i -g @anthropic-ai/claude-code`，然后在终端里 `claude` 并 `/login`。 |
| 「Codex，…」说没安装这个 agent | `npm i -g @agentclientprotocol/codex-acp`。 |
| Gemini 拒绝请求 | 自己把 `GEMINI_API_KEY` 设成 AI Studio 的免费 key，打开新终端，再启动 AirVibe。 |
| T3 Code：服务没运行或没有项目 | 启动 T3 Code；`airvibe setup --agent t3code --workdir <文件夹>` 会把文件夹加成项目。 |
| Orca：找不到命令行 | 先启动一次 Orca，或把 `[vibe] orca_cli` 设成它的 `orca` 程序路径。 |

## 应用和引擎

| 现象 | 办法 |
|---|---|
| 浮窗显示引擎未连接 | 在终端里运行 `airvibe serve` 看报错。 |
| doctor：端口被占用 | 加 `--port <别的端口>` 再运行一次安装程序。 |
| 本应用的快捷键没反应，日志里有「hotkey taken」 | 被别的应用占了（常见的是第二个 AirVibe）：关掉它，或在设置窗口里换键。 |
| 浮窗被全屏应用挡住 | 把该应用改成无边框窗口模式，或用控制台窗口。 |
| macOS：应用打不开，或按键没反应 | 见 [macOS](macos.md)：打开未签名的应用，以及「辅助功能」权限。 |
