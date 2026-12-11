// When the overlay lets clicks through. One state, three inputs:
//   the rule:  a game is in front (the engine says so, GET /foreground) and the rule is switched on (default), or
//              a program on the user's list ([overlay] click_through_apps) is in front, full screen or not;
//   by hand:   the tray, the settings window and Ctrl+Alt+M (`set`): on stays on until it is switched off, whatever
//              is in front (main.js keeps it across restarts); off while the rule has it on holds for as long as
//              that program stays in front;
//   the handle: the small dot on the overlay's bar, the only part that still takes a click (`handle`). It ends a
//              click-through switched on by hand; during a game it opens the overlay until the pointer has been off
//              it for `relockMs`, then clicks pass through again.
// While clicks pass through, and while the handle has opened the overlay during a game, the overlay cannot take the
// focus (the game keeps the keyboard); a click into one of its text fields asks for it (`type`).
// No Electron in here: main.js applies the result to the window; the engine's tests run it under node.
'use strict';

const RELOCK_MS = 3000;

function makeClickThrough(opts = {}) {
  const relockMs = opts.relockMs ?? RELOCK_MS;
  let auto = opts.auto !== false;  // the rule's switch ([overlay] game_click_through)
  let game = false;  // a game is in front
  let listed = false;  // a program on the user's list is in front
  let front = '';  // the program in front ('' = not known)
  let manual = null;  // true: switched on by hand; false: switched off by hand during this game; null: the rule decides
  let peek = false;  // the handle opened the overlay during a game
  let typing = false;  // ... and a text field was clicked: the overlay may take the focus
  let seen = 0;  // when the pointer was last on the overlay while it is open like that

  const byRule = () => (auto && game) || listed;
  const on = () => (manual !== null ? manual : byRule() && !peek);
  function settle() {  // without a game in front there is nothing to open and nothing to hold off
    if (byRule()) return;
    peek = false; typing = false;
    if (manual === false) manual = null;
  }

  return {
    on,
    why: () => (!on() ? null : manual ? 'manual' : listed && !(auto && game) ? 'app' : 'game'),  // the overlay's indicator, the tray
    manualOn: () => manual === true,  // what is kept across restarts
    auto: () => auto,
    peeking: () => peek,
    focusable: () => !on() && (!peek || typing),
    // the tray, the settings window, Ctrl+Alt+M
    set(want) {
      want = Boolean(want);
      peek = false; typing = false;
      manual = want === byRule() ? null : want;
    },
    // the dot on the overlay's bar was clicked
    handle(now = Date.now()) {
      manual = null;
      peek = byRule(); typing = false; seen = now;
    },
    // a text field of the overlay was clicked while the handle has it open: true when the focus may be taken
    type() {
      if (peek) typing = true;
      return !on();
    },
    // what is in front: a game, a program on the list, its name. Off by hand holds while that program stays in
    // front; another program that the rule puts on is on again
    foreground(isGame, isListed = false, exe = '') {
      exe = String(exe || '').toLowerCase();
      if (exe && front && exe !== front && manual === false) manual = null;
      if (exe) front = exe;
      game = Boolean(isGame); listed = Boolean(isListed); settle();
    },
    setAuto(v) { auto = Boolean(v); settle(); },
    // called often with where the pointer is (`over`: on the overlay, or the overlay has the focus); true when
    // the overlay just went back to letting clicks through
    pointer(over, now = Date.now()) {
      if (!peek) return false;
      if (over) { seen = now; return false; }
      if (now - seen < relockMs) return false;
      peek = false; typing = false;
      return true;
    },
  };
}

module.exports = { makeClickThrough, RELOCK_MS };
