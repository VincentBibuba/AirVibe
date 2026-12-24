// AirVibe overlay: which rows of the Vibe board are listed. Every row that works or waits on the owner is
// listed; of the finished ones only the `max` most recently finished, the rest are counted ("还有 N 个已完成").
// Loaded by the overlay before overlay.js (window.AirVibeBoard) and by the engine's tests under node
// (module.exports), so only plain JS here.
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.AirVibeBoard = api;
}(/** @type {any} */ (typeof self !== 'undefined' ? self : this), () => {
  'use strict';
  const DONE_MAX = 3;  // [vibe] overlay_done_max when the engine does not say

  // a usable limit: a whole number >= 0 (0 = no finished rows), anything else is the default
  function doneMax(value) {
    const n = Number(value);
    return value !== null && value !== '' && Number.isFinite(n) && n >= 0 ? Math.floor(n) : DONE_MAX;
  }

  // rows -> { active, finished, hidden }: `active` keeps its order, `finished` is newest first (by `when`,
  // rows without a time last, ties in their given order) and cut to `max` (Infinity = all), `hidden` counts
  // the cut ones
  function limitFinished(rows, max, isActive, when) {
    const active = []; const done = [];
    (rows || []).forEach((r) => (isActive(r) ? active : done).push(r));
    done.sort((a, b) => (Number(when(b)) || 0) - (Number(when(a)) || 0));
    const keep = max === Infinity ? done.length : Math.min(doneMax(max), done.length);
    return { active, finished: done.slice(0, keep), hidden: done.length - keep };
  }

  // The limit in use: the configured one (overlay_done_max), or one said by voice ("显示 10 条已完成",
  // "已完成全部显示") that holds until revert(): the overlay folding into the pill, leaving vibe mode, or
  // "恢复默认" (say('default')). Never saved, so a restart is back to the configured one too.
  function makeLimit(configured) {
    let base = doneMax(configured); let temp = null;
    return {
      value: () => (temp === null ? base : temp),
      temporary: () => temp !== null,
      configure(n) { const was = this.value(); base = doneMax(n); return this.value() !== was; },
      say(show) {  // a number, 'all' or 'default'; true when the limit changed
        const was = this.value();
        temp = show === 'all' ? Infinity : show === 'default' ? null : doneMax(show);
        return this.value() !== was;
      },
      revert() { const was = temp !== null && temp !== base; temp = null; return was; },
    };
  }

  // What a finished session told session 0 ("[report from #2] (done) task: …\nresult: …", one or several in a message)
  // -> [{ n, ok, text }]; null for anything else, a command above all. The overlay shows it in the user's words, never
  // the marker, which is written for the agent.
  const ORDER = /\nThe agent could not run\. Tell the user why;[^\n]*\s*$/;  // vibe_hub.py says this to session 0, not to the user
  function parseReports(text) {
    if (!/^\[report from #\d+\]/.test(text || '')) return null;
    return text.split(/\n\n(?=\[report from #\d+\])/).map((block) => {
      const m = /^\[report from #(\d+)\] ?(?:\((\w+)\) ?)?(?:task: ([^\n]*)\n?)?(?:result: ?)?([\s\S]*)$/.exec(block);
      return { n: Number(m[1]), ok: m[2] !== 'failed', text: (m[4].replace(ORDER, '').trim() || m[3] || '').trim() };
    });
  }

  return { DONE_MAX, doneMax, limitFinished, makeLimit, parseReports };
}));
