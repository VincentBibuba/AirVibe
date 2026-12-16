// macOS: the keys to hold and typing into other apps, done by the app because macOS gives a global key hook and
// synthetic keys only to an app the user allowed under Privacy & Security > Accessibility.
//
// - Keys: uiohook-napi sees every key down and up. Only keys that can be held (modifiers, F1-F24, Esc, Caps Lock)
//   are named to the engine (POST /keys); any other key pressed while one of them is down is sent as "other", so
//   the engine's hold rule (airvibe.keys.HoldKey) knows a shortcut was typed. No character ever leaves the app.
// - Typing: the text goes to the clipboard, Cmd+V is pressed once, and the clipboard gets back what it held. The
//   input method of the app in front does not matter (a paste bypasses it) and CJK text arrives whole.
// No Electron in here: main.js passes the hook, the clipboard and a sleep, the tests pass fakes.
'use strict';

// uiohook key codes -> the engine's key names (pynput's, as in [vibe] ptt_key)
const NAMES = {
  42: 'shift', 54: 'shift_r', 29: 'ctrl_l', 3613: 'ctrl_r', 56: 'alt_l', 3640: 'alt_r', 3675: 'cmd', 3676: 'cmd_r',
  1: 'esc', 58: 'caps_lock',
};
const F_CODES = [59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 87, 88, 91, 92, 93, 99, 100, 101, 102, 103, 104, 105, 106, 107];
F_CODES.forEach((code, i) => { NAMES[code] = `f${i + 1}`; });
const KEY_V = 47;
const KEY_ENTER = 28;
const KEY_META = 3675;

function keyName(code) { return NAMES[code] || ''; }

// the events the engine gets for a stream of key downs and ups: [name, down]
function makeForwarder(send) {
  const held = new Set();
  let otherSent = false;  // one "other" per hold is enough
  return {
    down(code) {
      const name = keyName(code);
      if (name) {
        if (held.has(name)) return;  // auto-repeat
        held.add(name); otherSent = false;
        send(name, true);
      } else if (held.size && !otherSent) {
        otherSent = true;
        send('other', true);
      }
    },
    up(code) {
      const name = keyName(code);
      if (name && held.delete(name)) send(name, false);
    },
  };
}

// start forwarding from a uiohook instance; returns stop()
function startKeys(hook, send) {
  const f = makeForwarder(send);
  const onDown = (e) => f.down(e.keycode);
  const onUp = (e) => f.up(e.keycode);
  hook.on('keydown', onDown);
  hook.on('keyup', onUp);
  hook.start();
  return () => { hook.removeListener?.('keydown', onDown); hook.removeListener?.('keyup', onUp); hook.stop(); };
}

// Paste `text` into the app in front: { clipboard, hook, sleep }; "\n" alone is the Enter key (send after a
// dictation). The clipboard's text, HTML, RTF and image come back afterwards.
async function pasteText({ clipboard, hook, sleep }, text) {
  if (text === '\n') { hook.keyTap(KEY_ENTER); return true; }
  const saved = { text: clipboard.readText(), html: clipboard.readHTML(), rtf: clipboard.readRTF() };
  const image = clipboard.readImage && clipboard.readImage();
  if (image && !image.isEmpty()) saved.image = image;
  clipboard.writeText(text);
  hook.keyTap(KEY_V, [KEY_META]);
  await sleep(400);  // the app in front reads the clipboard after the key
  const back = Object.fromEntries(Object.entries(saved).filter(([, v]) => v));
  if (Object.keys(back).length) clipboard.write(back); else clipboard.clear();
  return true;
}

// System Settings > Privacy & Security > Accessibility (opened, never clicked)
const ACCESSIBILITY_URL = 'x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility';

module.exports = { keyName, makeForwarder, startKeys, pasteText, ACCESSIBILITY_URL, KEY_V, KEY_META, KEY_ENTER };
