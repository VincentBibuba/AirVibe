[English](../en/keys.md) · **简体中文** · [日本語](../ja/keys.md)

# 按住哪个键

按住键做两件事：**说话**（给 agent 的指令）和**听写**（把话打到光标所在处）。安装时问一次；之后可以：

```sh
airvibe setup --keys list      # 这台电脑上的选项，标出推荐的那个
airvibe setup --keys mouse     # 写入一种
airvibe doctor                 # 你的键和什么冲突，每条给一个办法
```

（`airvibe` 在 Windows 上是 `engine\.venv\Scripts\airvibe`，在 macOS 上是 `engine/.venv/bin/airvibe`。）

## Windows

| `--keys` | 说话 | 听写 | 适合 |
|---|---|---|---|
| `mouse` | F14 | 右 Ctrl | 鼠标侧键、脚踏板或宏键设成发送 F14：没有别的东西会响应 F14 |
| `keyboard` | 右 Shift | 右 Ctrl | 任何键盘；装了中文输入法时不适合（Shift 会切换中/英） |
| `pause` | Pause | 右 Ctrl | 全尺寸键盘 |
| `one` | 右 Ctrl | 说「输入：…」 | 只用一个键；装了中文输入法时默认选它 |

## macOS

Mac 版是预览版：目前只在一台真机上跑过（iMac M1，8 GB，macOS 14.5），没有试麦克风、真实按键和粘贴（[macOS](macos.md)）。

| `--keys` | 说话 | 听写 | 适合 |
|---|---|---|---|
| `keyboard` | 右 Option | 右 Command | 所有 Mac 键盘；单独按住它们什么也不会发生 |
| `mouse` | F14 | 右 Command | 鼠标侧键或宏键设成发送 F14 |
| `one` | 右 Option | 说「输入：…」 | 只用一个键 |

在 Mac 上，要先在「辅助功能」里允许这个应用，键才会生效（[macOS](macos.md)）。

## 为什么是这些键

AirVibe 只是旁听这个键、不拦截它，所以系统、输入法和前台应用照样会对它做出反应：

| 键 | 它还会做什么 | 结论 |
|---|---|---|
| F13 … F24 | 什么都不做：键盘上没有这些键 | 最好，通过鼠标或脚踏板发送 |
| 右 Ctrl（Windows） | 单独按住时什么都不做 | 普通 PC 键盘上最好的键 |
| 右 Option、右 Command（Mac） | 单独按住时什么都不做；macOS 听写可以设成连按两下 Command | Mac 键盘上最好的键 |
| 右 Shift | 中文输入法按 Shift 切换中/英；Windows 按住 8 秒会弹出筛选键 | 只在没有中文输入法时用 |
| Alt（Windows） | 松开时焦点跳到菜单栏；欧洲键盘上是 AltGr | 不推荐 |
| Caps Lock | 切换大小写；在 Mac 上切换输入法 | 不推荐 |
| F1 … F12 | 应用会响应（F5 刷新、F12 打开开发者工具）；在 Mac 上是媒体键 | 不要单独用；Ctrl+F12 这样的组合可以 |
| Fn / 地球仪键、Control+空格（Mac） | 切换输入法、表情、听写 | 不推荐 |

`airvibe doctor` 会对照这台电脑检查你的键：已装的输入法、筛选键快捷方式、正在运行的其他听写工具，以及被别的程序占用的本应用快捷键。

## 把鼠标侧键设成 F14

在鼠标自己的软件里把这个键设成发送 **F14**，然后运行 `airvibe setup --keys mouse`：

- 罗技：Logi Options+ 或 G HUB > 这个按键 > 键盘快捷键 > F14。
- 雷蛇 Synapse、SteelSeries GG、海盗船 iCUE：这个按键 > 键盘功能 > F14。
- Windows 上任何鼠标：X-Mouse Button Control > 这个按键 > Simulated Keys > `{F14}`，选「按下并按住」。

## 本应用自己的快捷键

| Windows | Mac | 作用 |
|---|---|---|
| Ctrl+Alt+O | Cmd+Option+O | 控制台 |
| Ctrl+Alt+S | Cmd+Option+S | 框选一块屏幕，随下一条指令发送（目前仅 Windows） |
| Ctrl+Alt+H | Cmd+Option+H | 显示 / 隐藏浮窗 |
| Ctrl+Alt+M | Cmd+Option+M | 让点击穿过浮窗 |
| Ctrl+Alt+Shift+Space | Cmd+Option+Shift+Space | 麦克风常开（唤醒词「Claude」） |
| Ctrl+F12 | Cmd+F12 | 截图，随下一条指令发送（目前仅 Windows） |
