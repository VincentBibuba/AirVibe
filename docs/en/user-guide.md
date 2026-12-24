**English** · [简体中文](../zh-CN/user-guide.md) · [日本語](../ja/user-guide.md)

# User guide

For everyone who uses AirVibe without typing commands: everything here is a key, a button or the settings
window. (AI agents that work on your computer have their own manual, [AGENT_GUIDE.md](../../AGENT_GUIDE.md).)

## First start

1. Double-click the **AirVibe** shortcut in the AirVibe folder. On a Mac: **AirVibe.command**, then allow it under
   Accessibility ([macOS](macos.md)).
2. The overlay appears: a small dark bar that says "Idle". AirVibe also has an icon in the tray (bottom right of
   the screen on Windows, top right on a Mac).
3. Hold your talk key, say what your agent should do ("add a test for the parser"), let go. The overlay shows
   what the agent is doing.
4. Click into any text box, hold your dictation key, speak, let go: the words are typed there.

On a computer without a graphics card the first command can take up to a minute while the speech model loads. After
30 minutes without speech the model leaves memory, and the next words load it again (settings: Models and speech).

## Your keys

The installer picks the keys that fit your computer. Two cases are common on Windows:

| Your computer | Hold to talk to your agent | To dictate |
|---|---|---|
| No Chinese input method | Right Shift | hold Right Ctrl |
| A Chinese input method is installed (Shift switches 中/英 there) | Right Ctrl | start with "type:" / "输入：", or set a dictation key |
| A mouse side button set to F14 | the side button | hold Right Ctrl |
| A Mac | Right Option | hold Right Command |

To change them: settings window › **Hotkeys** › **Hold-to-talk key** or **Hold-to-dictate key**. Type a key name
such as `pause`, `f14` or `ctrl_r`; it works at once. Which keys are good and why: [keys](keys.md).

## The overlay

![The overlay](../images/overlay-en.png)

| Button | What it does |
|---|---|
| Verbatim | dictation types exactly what was heard, without the AI clean-up |
| Announce | AirVibe reads out what finished and what waits for you |
| 📷 | a screenshot goes with your next command |
| ⚙ | opens the settings window |
| ⧉ | opens the console: every session's steps (Ctrl+Alt+O) |
| ― | folds the overlay into a small pill |
| Talk (next to the text box) | click instead of holding the talk key |
| Always on | the microphone listens all the time; start a command with "Claude" |
| Conversation (last button) | conversation mode: replies are read aloud, then AirVibe listens for your answer |

You can also type a command into the text box and press Enter. The tray icon's menu has the same switches, the
permission mode, **Start with Windows** and **Quit AirVibe**.

![The console](../images/console-en.png)

## The settings window

Open it with ⚙ on the overlay, or **Settings…** in the tray menu. The sections are listed at the top; the search
box finds a setting by any word. A change is saved the moment you make it; a few take effect after AirVibe
restarts, and the window says so. Every setting, explained: [all settings](settings.md).

The ones people change most:

| You want | Section › setting |
|---|---|
| AirVibe in your language | Basics › Language |
| Your languages recognised | Basics › Your languages |
| A see-through overlay | Basics › Overlay opacity |
| Bigger text on the overlay | Basics › Overlay text size |
| Clicks to pass through the overlay while you work in a program | Basics › Programs that switch click-through on |
| The agent to stop before every edit and command | Vibe › Permission mode › manual (shows what was refused; with Claude Code you cannot allow it by voice yet) |
| Another speech engine | Models and speech › Speech engine (the recommended one is marked; restart AirVibe) |
| A slower or faster voice | Sound › Speaking speed |
| Everything louder or quieter, or silent | Sound › Master volume, Mute all |
| Only the announcements, replies or the ask sound quieter | Sound › the volume of that kind (**Play** lets you hear it) |

## Common problems

| Problem | What to press |
|---|---|
| The overlay says the engine is offline | Tray › **Quit AirVibe**, then double-click the **AirVibe** shortcut again |
| Holding Right Shift switches 中/英 | Settings › Hotkeys › Hold-to-talk key: type `ctrl_r` |
| Nothing is typed | Click into the text box first; apps run as administrator refuse typed keys |
| The clean-up changed your words | **Verbatim** on the overlay |
| Names come out wrong | Settings › Models and speech › Recognition hotwords: add them. Correct a word once or twice and AirVibe learns it |
| The overlay is in the way | ― folds it; Ctrl+Alt+M lets clicks pass through |
| The overlay shows in your screen share | Tray › **Hide the overlay while presenting** |
| The agent does nothing | It may need you to sign in: see [agents](agents.md), or ask your AI (below) |
| Something else | [Troubleshooting](troubleshooting.md), or ask your AI (below) |

## Ask your AI to change it

If you use Claude Code, Codex, Gemini CLI or another coding agent, it can change any setting and check that
AirVibe works. Open it in the AirVibe folder and say what you want in your own words, for example:

```text
Make the AirVibe overlay more transparent.
Change my AirVibe talk key to the Pause key.
AirVibe does not understand my Japanese, can you check why?
Add VS Code to the programs that make the AirVibe overlay click-through.
Switch AirVibe to Codex.
AirVibe reads replies too fast, slow the voice down.
```

The installer gave your agent AirVibe's manual for agents, so it knows where everything is. It changes settings
the same way the settings window does, and it asks you before anything that costs money or signs in.
