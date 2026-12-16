// The overlay's ❓ notice (app/src/overlay/asks.js) under node: a question stays until it is settled or
// closed, several show as the newest with a count (or a short list), what waited at start comes one by one.
// Run by tests/test_ask_sound.py (skipped when node is missing); alone: node tests/js/overlay_asks.test.cjs
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const { LIST_MAX, makeAsks } = require(path.join(__dirname, '..', '..', '..', 'app', 'src', 'overlay', 'asks.js'));

// one question: shown until it is settled, however long that takes (no timer here at all)
let a = makeAsks();
assert.deepEqual(a.view(), { hidden: true, text: '', more: 0, all: [] });
assert.equal(a.event({ type: 'vibe_ask', key: 'agent:3', text: '修登录页在问：用 JWT 吗？' }), true);
assert.equal(a.view().text, '❓ 修登录页在问：用 JWT 吗？');
assert.equal(a.event({ type: 'vibe_ask_settled', key: 'chat:other' }), false);  // another question: no change
assert.equal(a.view().hidden, false);
assert.equal(a.event({ type: 'vibe_ask_settled', key: 'agent:3' }), true);
assert.equal(a.view().hidden, true);

// several: the newest with how many more; the same one asked again moves to the front, not counted twice
a = makeAsks();
a.event({ type: 'vibe_ask', key: 'agent:1', text: 'A？' });
a.event({ type: 'vibe_ask', key: 'item:life:7:0', text: 'B？' });
a.event({ type: 'vibe_ask', key: 'agent:2', text: 'C？' });
assert.deepEqual([a.view().text, a.view().more], ['❓ C？', 2]);
a.event({ type: 'vibe_ask', key: 'agent:1', text: 'A2？' });
assert.deepEqual([a.view().text, a.view().more], ['❓ A2？', 2]);
assert.equal(a.view(true).text, '❓ A2？\n❓ C？\n❓ B？');  // unfolded: newest first
a.event({ type: 'vibe_ask_settled', key: 'agent:1' });
assert.deepEqual([a.view().text, a.view().more], ['❓ C？', 1]);

// × closes the notice; a new question brings it back with only that one
a.dismiss();
assert.equal(a.view().hidden, true);
a.event({ type: 'vibe_ask', key: 'agent:5', text: 'D？' });
assert.deepEqual([a.view().text, a.view().more], ['❓ D？', 0]);

// what waited when the engine started: one event, each question its own entry, each settled on its own
a = makeAsks();
a.event({ type: 'vibe_ask', kind: 'summary', text: '有 2 件事在等你决定', asks: [{ key: 'agent:1', text: 'a 在问：x' }, { key: 'agent:2', text: 'b 在问：y' }] });
assert.deepEqual([a.view().text, a.view().more], ['❓ b 在问：y', 1]);
a.event({ type: 'vibe_ask_settled', key: 'agent:2' });
a.event({ type: 'vibe_ask_settled', key: 'agent:1' });
assert.equal(a.view().hidden, true);

// an engine without keys: the text is the key, × closes it
a = makeAsks();
a.event({ type: 'vibe_ask', text: 'old engine' });
assert.equal(a.view().text, '❓ old engine');

// the list is short
a = makeAsks();
for (let i = 0; i < 12; i += 1) a.event({ type: 'vibe_ask', key: 'k' + i, text: 'q' + i });
assert.equal(a.view(true).text.split('\n').length, LIST_MAX);
assert.equal(a.view().more, 11);
assert.equal(a.event({ type: 'vibe_done' }), false);
console.log('ok');
