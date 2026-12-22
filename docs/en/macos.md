**English** · [简体中文](../zh-CN/macos.md) · [日本語](../ja/macos.md)

# AirVibe on a Mac

The macOS version is a preview: it was run on one real Mac so far (iMac M1, 8 GB, macOS 14.5), without the microphone,
real keys and pasting.

## What works

| | On a Mac |
|---|---|
| Engine, agents, `airvibe doctor`, `airvibe selftest` | Yes |
| Speech recognition | On the CPU: SenseVoice or Fun-ASR-Nano (no CUDA on a Mac) |
| Microphone | Yes; macOS asks once for access |
| Hold-to-talk and dictation keys | Yes, after you allow the app under Accessibility |
| Typing dictated text into the app in front | Yes: pasted with Cmd+V, your clipboard is put back afterwards |
| Overlay, console, settings window | Yes |
| Screen context (the text around the cursor, screenshots, a screen area) | No: it needs the Screen Recording permission |
| Rewriting a selected text by voice | No |

## Seen on a real Mac, and not tried yet

On an iMac M1 with 8 GB and macOS 14.5 these ran: `install.sh` with and without Node.js, `airvibe doctor` and
`airvibe selftest`; SenseVoice-Small on generated Chinese, Japanese and English speech (3 to 5 s each, recognised in
about 0.1 s); the overlay, the console, the settings window, and typed commands to a stand-in for Claude Code;
a .dmg built there, with its setup run from a terminal.

Not tried on a real Mac yet: **recording from a real microphone, the key hook with real keys, and pasting into another
app**; nor a real agent, macOS's warning about a downloaded .dmg, and the setup window. If one does not work, please
open an issue with what `airvibe doctor` prints.

## Allow the app

1. Start AirVibe (double-click `AirVibe.command` in the folder, or the app from the .dmg).
2. A notice says AirVibe needs the **Accessibility** permission: click **Open System Settings**.
3. In System Settings > Privacy & Security > Accessibility, switch on **AirVibe** (or **Electron** when you
   started it from the folder). The keys work a few seconds later, no restart.
4. The first time you talk, macOS asks for the **microphone**: allow it.

AirVibe watches only the keys that can be held (modifier and F keys) and never what you type. Without the
permission, dictated text goes to the clipboard and the overlay says so: press Cmd+V yourself.

## Open the .dmg

The .dmg is built by the project's CI. It is not signed with an Apple certificate or notarized (that needs a paid
Apple account), so macOS warns the first time:

- macOS 14 or older: right-click (or Control-click) the app > **Open** > **Open**.
- macOS 15 or newer: open it once, then System Settings > Privacy & Security > **Open Anyway** near the bottom.
- Or, in a terminal: `xattr -dr com.apple.quarantine "/Applications/AirVibe.app"`.

The first start sets up the engine by itself; `install.sh` is only for a clone. After an update macOS may ask for the
permissions again: the app's signature is a new one with every build.

## Keys on a Mac

Right Option talks, Right Command dictates (`airvibe setup --keys keyboard`); `--keys mouse` puts the talk key on
F14 (a mouse button). The app's shortcuts are Cmd+Option+… ([keys](keys.md)). Two of them are also macOS
shortcuts: Cmd+Option+H (hide other apps) and Cmd+Option+Space (Finder search); which one wins was not checked
on a real Mac. F1-F12 are media keys unless Fn is held; Caps Lock and Fn / Globe switch the input source; macOS
Dictation can be set to Command pressed twice. `airvibe doctor` lists what applies to your Mac.
