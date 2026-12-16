[English](../en/macos.md) · **简体中文** · [日本語](../ja/macos.md)

# 在 Mac 上使用 AirVibe

Mac 版为预览版，尚未在真机测试。

## 能用的

| | 在 Mac 上 |
|---|---|
| 引擎、agent、`airvibe doctor`、`airvibe selftest` | 能（在 CI 的 Apple 芯片机器上测过） |
| 语音识别 | 在 CPU 上：SenseVoice 或 Fun-ASR-Nano（Mac 没有 CUDA） |
| 麦克风 | 能；macOS 会问一次是否允许 |
| 按住说话键、听写键 | 能，要先在「辅助功能」里允许本应用 |
| 把听写的文字打进前台应用 | 能：用 Cmd+V 粘贴，之后把剪贴板原来的内容放回去 |
| 浮窗、控制台、设置窗口 | 能 |
| 屏幕上下文（光标附近的文字、截图、框选屏幕） | 不能：需要「屏幕录制」权限 |
| 用语音改写选中的文字 | 不能 |

## 还没在真的 Mac 上试过的

CI 跑在没有键盘、麦克风、也没有人操作的 Mac 上：它会安装、打包应用、和引擎一起启动，并确认两者都有应答。以下几点还没在真的 Mac 上试过：
**用真麦克风录音、用真键盘触发按键钩子、粘贴进别的应用**。哪一项不好用，请附上 `airvibe doctor` 的输出提一个 issue。

## 允许本应用

1. 启动 AirVibe（双击文件夹里的 `AirVibe.command`，或打开 .dmg 里的应用）。
2. 会出现提示，说 AirVibe 需要「**辅助功能**」权限：点 **打开系统设置**。
3. 在 系统设置 › 隐私与安全性 › 辅助功能 里打开 **AirVibe**（从文件夹启动时显示为 **Electron**）。几秒后按键就能用，不用重启。
4. 第一次说话时，macOS 会询问**麦克风**权限：请允许。

AirVibe 只看可以按住的键（修饰键和 F 键），从不读你打的字。没给权限时，听写的文字会放到剪贴板，浮窗会提示：请自己按 Cmd+V。

## 打开 .dmg

.dmg 由项目的 CI 打包，没有签名也没有公证（那需要付费的 Apple 账号），所以第一次打开时 macOS 会警告：

- macOS 14 及更早：右键（或按住 Control 点按）应用 › **打开** › **打开**。
- macOS 15 及更新：先打开一次，再到 系统设置 › 隐私与安全性，在下方点 **仍要打开**。
- 或者在终端里：`xattr -dr com.apple.quarantine "/Applications/AirVibe.app"`。

应用需要 `install.sh` 装好的引擎（它从数据文件夹里读位置）：请先运行 `install.sh`。

## Mac 上的按键

右 Option 说话，右 Command 听写（`airvibe setup --keys keyboard`）；`--keys mouse` 把说话键放到 F14（鼠标按键）上。本应用的快捷键是
Cmd+Option+…（[按键](keys.md)）。其中两个也是 macOS 自己的快捷键：Cmd+Option+H（隐藏其他应用）和 Cmd+Option+Space（访达搜索）；
谁优先还没在真的 Mac 上确认过。F1-F12 不按 Fn 时是媒体键；Caps Lock 和 Fn / 地球仪键会切换输入法；macOS 听写可以设成连按两下 Command。
`airvibe doctor` 会列出适用于你这台 Mac 的情况。
