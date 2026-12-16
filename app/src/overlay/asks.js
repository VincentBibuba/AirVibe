// AirVibe overlay: the ❓ notice of what waits on the owner. The engine sends its whole waiting list
// (`vibe_waiting`: chats, bots' items, sessions' own questions) whenever it changes and when the overlay connects,
// so the notice shows exactly that list, each entry with where it comes from; × hides the entries listed now
// (they stay open and can still be answered by voice) until a new one comes. Several show as the newest with how
// many more (or, unfolded, a short list). An engine that sends no list: each `vibe_ask` stays until its
// `vibe_ask_settled` or ×. Loaded by the overlay before overlay.js (window.AirVibeAsks) and by the engine's tests
// under node (module.exports), so only plain JS here.
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.AirVibeAsks = api;
}(/** @type {any} */ (typeof self !== 'undefined' ? self : this), () => {
  'use strict';
  const LIST_MAX = 8;  // lines of the unfolded list

  // labels: { chat, item, session } -> the words put before an entry of that source (none: no label)
  function makeAsks(labels = {}) {
    const open = new Map();  // key -> { text, source }, oldest first (asked again: moves to the end)
    const closed = new Set();  // ×: listed keys not shown until they leave the list
    let listed = false;  // the engine sends its list: that is the notice, the single events are not used
    const add = (key, text, source) => { open.delete(key); open.set(key, { text, source }); };
    const line = (e) => '❓ ' + (labels[e.source] ? labels[e.source] + ' · ' : '') + e.text;
    return {
      // an engine event; true when the notice may have changed
      event(ev) {
        if (ev.type === 'vibe_waiting') {
          listed = true;
          const keys = new Set((ev.entries || []).map((e) => e.key));
          [...closed].forEach((k) => { if (!keys.has(k)) closed.delete(k); });
          open.clear();
          (ev.entries || []).forEach((e) => { if (!closed.has(e.key)) open.set(e.key, { text: e.text, source: e.source }); });
          return true;
        }
        if (listed) return false;
        if (ev.type === 'vibe_ask') {
          if (Array.isArray(ev.asks) && ev.asks.length) ev.asks.forEach((a) => add(a.key, a.text, a.source));  // waited at start
          else add(ev.key || 'text:' + ev.text, ev.text, ev.source);  // an engine without keys: only × closes it
          return true;
        }
        if (ev.type === 'vibe_ask_settled') return open.delete(ev.key);
        return false;
      },
      dismiss() { open.forEach((_, k) => closed.add(k)); open.clear(); },  // ×: still open in Orca, answerable by voice
      get size() { return open.size; },
      // what to show: { hidden, text, more (how many besides the newest), all (newest first, as shown) }
      view(list = false) {
        const all = [...open.values()].reverse().map(line);
        if (!all.length) return { hidden: true, text: '', more: 0, all };
        const lines = list && all.length > 1 ? all.slice(0, LIST_MAX) : all.slice(0, 1);
        return { hidden: false, text: lines.join('\n'), more: all.length - 1, all };
      },
    };
  }

  return { LIST_MAX, makeAsks };
}));
