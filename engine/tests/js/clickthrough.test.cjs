// When the overlay lets clicks through (app/src/clickthrough.js) under node: the rule follows the foreground,
// the dot on the bar gives the overlay back, and what is switched by hand wins over the rule.
// Run by tests/test_foreground.py (skipped when node is missing); alone: node tests/js/clickthrough.test.cjs
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const { makeClickThrough } = require(path.join(__dirname, '..', '..', '..', 'app', 'src', 'clickthrough.js'));

const is = (ct, on, why, focusable) => assert.deepEqual([ct.on(), ct.why(), ct.focusable()], [on, why, focusable]);

// the rule: on while a game is in front, off when another window is; never the focus while on
let ct = makeClickThrough({ relockMs: 3000 });
is(ct, false, null, true);
ct.foreground(true); is(ct, true, 'game', false);
ct.foreground(false); is(ct, false, null, true);
ct.foreground(true);

// the dot during a game: the overlay takes clicks (still without the focus) until the pointer has been off it 3 s
ct.handle(1000); is(ct, false, null, false);
assert.equal(ct.pointer(true, 2000), false);  // on the overlay
assert.equal(ct.pointer(false, 4999), false);  // off it for 2.999 s
is(ct, false, null, false);
assert.equal(ct.pointer(false, 5000), true); is(ct, true, 'game', false);  // clicks pass again
assert.equal(ct.pointer(false, 9000), false);  // nothing more to do
// a text field clicked while it is open: now it may take the focus; leaving the game ends all of it
ct.handle(0); assert.equal(ct.type(), true); is(ct, false, null, true);
ct.foreground(false); ct.foreground(true); is(ct, true, 'game', false);
assert.equal(ct.type(), false);  // not while clicks pass through

// by hand wins over the rule. Off during a game: stays off while that game is in front, the rule is back after
ct.set(false); is(ct, false, null, true);
ct.foreground(true); assert.equal(ct.pointer(false, 99999), false); is(ct, false, null, true);
ct.foreground(false); ct.foreground(true); is(ct, true, 'game', false);
ct.set(false); ct.set(true); is(ct, true, 'game', false);  // on again during the game: the rule's, so it ends with the game
ct.foreground(false); is(ct, false, null, true);
// on by hand: whatever is in front, until it is switched off or the dot is clicked
ct.set(true); is(ct, true, 'manual', false);
ct.foreground(true); ct.foreground(false); is(ct, true, 'manual', false);
ct.handle(0); is(ct, false, null, true);  // no game: simply off
ct.set(true); ct.set(false); is(ct, false, null, true);

// the rule switched off ([overlay] game_click_through = false): a game changes nothing, by hand still works
ct = makeClickThrough({ auto: false });
ct.foreground(true); is(ct, false, null, true);
ct.set(true); is(ct, true, 'manual', false);
ct.set(false); ct.setAuto(true); is(ct, true, 'game', false);
ct.handle(0); ct.setAuto(false); is(ct, false, null, true);  // switched off while the dot had it open

// the user's own programs ([overlay] click_through_apps): on while one is in front, full screen or not, off
// when it leaves; also with the game rule switched off
ct = makeClickThrough({ auto: false });
ct.foreground(false, true, 'notion.exe'); is(ct, true, 'app', false);
assert.equal(ct.manualOn(), false);
ct.foreground(false, false, 'code.exe'); is(ct, false, null, true);
// switched off by hand while it is in front: off until it has left the front, on again the next time
ct.foreground(false, true, 'notion.exe'); ct.set(false); is(ct, false, null, true);
ct.foreground(false, true, 'notion.exe'); is(ct, false, null, true);  // still in front
ct.foreground(false, true, 'Notion.exe'); is(ct, false, null, true);  // the same program, the name's case aside
ct.foreground(false, false, 'code.exe'); ct.foreground(false, true, 'notion.exe'); is(ct, true, 'app', false);
// off by hand, then straight to another listed program: that one switches it on again
ct.set(false); ct.foreground(false, true, 'obsidian.exe'); is(ct, true, 'app', false);
// switched on by hand wins over the list: it stays on when the program leaves, and it is what is kept across
// restarts (main.js writes manualOn); the dot ends it
ct.foreground(false, false, 'code.exe'); ct.set(true); is(ct, true, 'manual', false);
assert.equal(ct.manualOn(), true);
ct.foreground(false, true, 'notion.exe'); ct.foreground(false, false, 'code.exe'); is(ct, true, 'manual', false);
ct.handle(0); is(ct, false, null, true); assert.equal(ct.manualOn(), false);
// the dot while a listed program is in front opens the overlay until the pointer has been off it a while
ct.foreground(false, true, 'notion.exe'); ct.handle(1000); is(ct, false, null, false);
assert.equal(ct.pointer(false, 4000), true); is(ct, true, 'app', false);
// a game and a listed program: the game's rule names it while it is on
ct.setAuto(true); ct.foreground(true, true, 'notion.exe'); is(ct, true, 'game', false);
// at start (main.js): kept on from the last run, nothing known in front yet
ct = makeClickThrough(); ct.set(true); is(ct, true, 'manual', false); assert.equal(ct.manualOn(), true);
console.log('ok');
