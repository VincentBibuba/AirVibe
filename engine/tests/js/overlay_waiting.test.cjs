// The overlay's ❓ notice shows the engine's waiting list (app/src/overlay/asks.js): each entry with its
// source, nothing kept from before (an engine restart), × hides what is listed until a new entry comes.
// Run by tests/test_waiting.py (skipped when node is missing); alone: node tests/js/overlay_waiting.test.cjs
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const { makeAsks } = require(path.join(__dirname, '..', '..', '..', 'app', 'src', 'overlay', 'asks.js'));

const labels = { chat: '聊天', item: 'bot 事项', session: '会话' };
const list = (...entries) => ({ type: 'vibe_waiting', entries: entries.map(([key, source, text]) => ({ key, source, text })) });

// a question kept from before the engine restarted is replaced by the engine's list
const a = makeAsks(labels);
a.event({ type: 'vibe_ask', key: 'agent:9', text: 'stale？' });
assert.equal(a.event(list(['item:a1b2:0', 'item', '调度 Hub在问：发布？'])), true);
assert.deepEqual([a.view().text, a.view().more], ['❓ bot 事项 · 调度 Hub在问：发布？', 0]);

// every source is shown with its label, newest first; single events no longer change it
a.event(list(['item:a1b2:0', 'item', '发布？'], ['agent:3', 'chat', '修登录页在问：JWT？'], ['agent:1', 'session', '1号在问：合并吗？']));
assert.equal(a.view(true).text, '❓ 会话 · 1号在问：合并吗？\n❓ 聊天 · 修登录页在问：JWT？\n❓ bot 事项 · 发布？');
assert.equal(a.event({ type: 'vibe_ask_settled', key: 'agent:1' }), false);
assert.equal(a.size, 3);

// handled: gone with the next list
a.event(list(['item:a1b2:0', 'item', '发布？']));
assert.deepEqual([a.view().text, a.view().more], ['❓ bot 事项 · 发布？', 0]);

// ×: what is listed stays hidden; a new entry shows alone; one that left and came back shows again
a.dismiss();
a.event(list(['item:a1b2:0', 'item', '发布？']));
assert.equal(a.view().hidden, true);
a.event(list(['item:a1b2:0', 'item', '发布？'], ['agent:4', 'chat', 'B？']));
assert.deepEqual([a.view().text, a.view().more], ['❓ 聊天 · B？', 0]);
a.event(list(['agent:4', 'chat', 'B？']));
a.event(list(['agent:4', 'chat', 'B？'], ['item:a1b2:0', 'item', '发布？']));
assert.deepEqual([a.view().text, a.view().more], ['❓ bot 事项 · 发布？', 1]);
console.log('ok');
