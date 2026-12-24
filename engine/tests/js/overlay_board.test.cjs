// The overlay's Vibe board limit (app/src/overlay/board.js) under node: working and waiting rows always listed,
// finished rows newest first and cut to the limit, the cut ones counted.
// Run by tests/test_overlay_board.py (skipped when node is missing); alone: node tests/js/overlay_board.test.cjs
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { DONE_MAX, doneMax, limitFinished, makeLimit, parseReports } = require(path.join(__dirname, '..', '..', '..', 'app', 'src', 'overlay', 'board.js'));

const active = (a) => a.state === 'working' || a.state === 'asking';
const when = (a) => a.updated;
const names = (rows) => rows.map((a) => a.name);

// 2 working, 1 waiting, 8 finished (Orca: done or idle), in Orca's own order
const rows = [
  { name: 'w1', state: 'working', updated: 10 }, { name: 'f1', state: 'done', updated: 100 },
  { name: 'f2', state: 'idle', updated: 800 }, { name: 'a1', state: 'asking', updated: 5 },
  { name: 'f3', state: 'done', updated: 300 }, { name: 'f4', state: 'done', updated: 700 },
  { name: 'f5', state: 'idle' }, { name: 'w2', state: 'working', updated: 1 },
  { name: 'f6', state: 'done', updated: 200 }, { name: 'f7', state: 'done', updated: 600 },
  { name: 'f8', state: 'idle', updated: 400 },
];

let r = limitFinished(rows, 3, active, when);
assert.deepEqual(names(r.active), ['w1', 'a1', 'w2']);  // all of them, in the given order
assert.deepEqual(names(r.finished), ['f2', 'f4', 'f7']);  // the three most recently finished, newest first
assert.equal(r.hidden, 5);

r = limitFinished(rows, 0, active, when);  // 0: no finished rows, only the count
assert.deepEqual(names(r.active), ['w1', 'a1', 'w2']);
assert.deepEqual(r.finished, []);
assert.equal(r.hidden, 8);

r = limitFinished(rows, 20, active, when);  // more room than rows: all, a row without a time last
assert.equal(r.finished.length, 8);
assert.equal(r.hidden, 0);
assert.equal(r.finished[7].name, 'f5');

// only working and waiting: nothing to cut, however small the limit
r = limitFinished(rows.filter(active), 0, active, when);
assert.equal(r.active.length, 3);
assert.equal(r.hidden, 0);

// ties keep the given order; an empty or missing list is fine
r = limitFinished([{ name: 'x', state: 'done' }, { name: 'y', state: 'done' }], 1, active, when);
assert.deepEqual(names(r.finished), ['x']);
assert.deepEqual(limitFinished(undefined, 3, active, when), { active: [], finished: [], hidden: 0 });

// the limit: a whole number >= 0, anything else is the default
assert.equal(DONE_MAX, 3);
assert.equal(doneMax(5), 5);
assert.equal(doneMax('2'), 2);
assert.equal(doneMax(0), 0);
assert.equal(doneMax(2.7), 2);
for (const bad of [undefined, null, '', 'many', -1, NaN, Infinity]) assert.equal(doneMax(bad), DONE_MAX, String(bad));
assert.equal(limitFinished(rows, undefined, active, when).finished.length, 3);

// Infinity lists every finished row (a count said by voice: "已完成全部显示")
r = limitFinished(rows, Infinity, active, when);
assert.equal(r.finished.length, 8);
assert.equal(r.hidden, 0);

// the revert rule: a count said by voice holds until revert() (the overlay folds into the pill or leaves
// vibe mode) or "恢复默认"; the configured one stays underneath and is what comes back
const lim = makeLimit(3);
assert.equal(lim.value(), 3);
assert.equal(lim.temporary(), false);
assert.equal(lim.say(10), true);
assert.equal(lim.value(), 10);
assert.equal(lim.temporary(), true);
assert.equal(lim.configure(5), false);  // the settings window changes the default; the said count still holds
assert.equal(lim.value(), 10);
assert.equal(lim.revert(), true);  // folded: back to the configured one
assert.equal(lim.value(), 5);
assert.equal(lim.temporary(), false);
assert.equal(lim.revert(), false);  // nothing to undo: no redraw
assert.equal(lim.say('all'), true);
assert.equal(lim.value(), Infinity);
assert.equal(limitFinished(rows, lim.value(), active, when).hidden, 0);
assert.equal(lim.say('default'), true);  // "恢复默认"
assert.equal(lim.value(), 5);
assert.equal(lim.say(5), false);  // the same number as the default: nothing changes on screen
assert.equal(lim.revert(), false);
assert.equal(lim.configure(2), true);
assert.equal(makeLimit(undefined).value(), DONE_MAX);
assert.equal(makeLimit(0).value(), 0);

// what finished sessions tell session 0: the engine's marker is taken apart, anything else is left alone
const one = '[report from #2] (done) task: Fix the test\nresult: Fixed.\n\nTwo tests pass.';
assert.deepEqual(parseReports(one), [{ n: 2, ok: true, text: 'Fixed.\n\nTwo tests pass.' }]);
assert.deepEqual(parseReports(`${one}\n\n[report from #12] (failed) task: Add a page\nresult: `),
  [{ n: 2, ok: true, text: 'Fixed.\n\nTwo tests pass.' }, { n: 12, ok: false, text: 'Add a page' }]);
assert.deepEqual(parseReports('[report from #3] something else'), [{ n: 3, ok: true, text: 'something else' }]);
// what the engine tells session 0 to do about it is not for the user (the sentence as vibe_hub.py has it)
const hub = fs.readFileSync(path.join(__dirname, '..', '..', 'airvibe', 'vibe_hub.py'), 'utf8');
const order = /body \+= "\\n(The agent could not run[^"]+)"/.exec(hub)[1];
assert.deepEqual(parseReports(`[report from #4] (failed) task: Add a page\nresult: Codex is signed out.\nRun codex login.\n${order}`),
  [{ n: 4, ok: false, text: 'Codex is signed out.\nRun codex login.' }]);
assert.deepEqual(parseReports(`[report from #4] (failed) task: Add a page\nresult: \n${order}\n\n${one}`),
  [{ n: 4, ok: false, text: 'Add a page' }, { n: 2, ok: true, text: 'Fixed.\n\nTwo tests pass.' }]);
for (const text of ['Fix the test', '› [report from #2] (done)', '', undefined]) assert.equal(parseReports(text), null);

console.log('overlay board: ok');
