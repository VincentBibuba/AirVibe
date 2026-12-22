**English** · [简体中文](../zh-CN/keys.md) · [日本語](../ja/keys.md)

# Which key to hold

You hold a key for two things: **talk** (a command for your agent) and **dictate** (words typed where the
cursor is). The installer asks once; later:

```sh
airvibe setup --keys list      # the choices on this computer, the recommended one marked
airvibe setup --keys mouse     # write one
airvibe doctor                 # what your keys clash with, one fix each
```

(`airvibe` is `engine\.venv\Scripts\airvibe` on Windows and `engine/.venv/bin/airvibe` on macOS.)

## Windows

| `--keys` | Talk | Dictate | For |
|---|---|---|---|
| `mouse` | F14 | Right Ctrl | A mouse side button, pedal or macro key set to send F14: nothing else reacts to F14 |
| `keyboard` | Right Shift | Right Ctrl | Any keyboard; not with a Chinese input method (Shift switches 中/英) |
| `pause` | Pause | Right Ctrl | Full-size keyboards |
| `one` | Right Ctrl | say "type: …" | One key; picked when a Chinese input method is installed |

## macOS

The macOS version is a preview: it was run on one real Mac so far (iMac M1, 8 GB, macOS 14.5), without the microphone,
real keys and pasting ([macOS](macos.md)).

| `--keys` | Talk | Dictate | For |
|---|---|---|---|
| `keyboard` | Right Option | Right Command | Every Mac keyboard; nothing reacts to them held alone |
| `mouse` | F14 | Right Command | A mouse side button or macro key set to send F14 |
| `one` | Right Option | say "type: …" | One key |

On a Mac the keys work only after you allow the app under Accessibility ([macOS](macos.md)).

## Why these keys

AirVibe watches the key and lets it through, so the key also does what the system, the input method or the app
in front does with it:

| Key | What else it does | Verdict |
|---|---|---|
| F13 … F24 | Nothing: no keyboard has them | Best, through a mouse or pedal |
| Right Ctrl (Windows) | Nothing when held alone | Best key of a plain PC keyboard |
| Right Option, Right Command (Mac) | Nothing when held alone; macOS Dictation can be set to Command pressed twice | Best keys of a Mac keyboard |
| Right Shift | A Chinese input method switches 中/英 on Shift; Windows offers Filter Keys after 8 seconds | Only without a Chinese input method |
| Alt (Windows) | Letting go focuses the menu bar; AltGr on European layouts | Not offered |
| Caps Lock | Toggles capitals; switches the input source on a Mac | Not offered |
| F1 … F12 | Apps react (F5 reloads, F12 opens DevTools); media keys on a Mac | Not alone; a combination such as Ctrl+F12 is fine |
| Fn / Globe, Control+Space (Mac) | Switch the input source, emoji, Dictation | Not offered |

`airvibe doctor` checks your keys against this computer: the input methods, the Filter Keys shortcut, other
dictation tools that are running, and the app's shortcuts that another program holds.

## A mouse side button as F14

Set the button to send **F14** in the mouse's own software, then `airvibe setup --keys mouse`:

- Logitech: Logi Options+ or G HUB > the button > keyboard shortcut > F14.
- Razer Synapse, SteelSeries GG, Corsair iCUE: the button > keyboard function > F14.
- Windows, any mouse: X-Mouse Button Control > the button > Simulated Keys > `{F14}`, "pressed and held".

## The app's own shortcuts

| Windows | Mac | What |
|---|---|---|
| Ctrl+Alt+O | Cmd+Option+O | Console |
| Ctrl+Alt+S | Cmd+Option+S | Drag a screen area: it goes with the next command (Windows only for now) |
| Ctrl+Alt+H | Cmd+Option+H | Show / hide the overlay |
| Ctrl+Alt+M | Cmd+Option+M | Let clicks pass through the overlay |
| Ctrl+Alt+Shift+Space | Cmd+Option+Shift+Space | Microphone always on (wake word "Claude") |
| Ctrl+F12 | Cmd+F12 | Screenshot for the next command (Windows only for now) |
