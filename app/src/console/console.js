'use strict';
// AirVibe console: the full window next to the overlay. It reads the engine's event stream (the same one the
// overlay reads) and shows everything at once: vibe sessions and how session 0 hands work to the others,
// each session's whole run (commands, every tool call, replies) and a timeline.

(() => {
  // an element of this window's page by id: any, its kind is whatever the HTML has (tools/check_dom_ids.py checks the ids)
  /** @type {(id: string) => any} */
  const $ = (id) => document.getElementById(id);
  /** @type {<K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string | null, text?: string | null) => HTMLElementTagNameMap[K]} */
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const SVG = 'http://www.w3.org/2000/svg';
  const sv = (tag, attrs, text) => { const e = document.createElementNS(SVG, tag); for (const k in attrs || {}) e.setAttribute(k, attrs[k]); if (text != null) e.textContent = text; return e; };

  const I18N = window.airvibeI18n.forWindow();  // the UI language and its words (app/src/i18n)
  const t = I18N.dict('console');
  const NAME = 'AirVibe';  // the app's own lines in the feed

  // ---------------------------------------------------------------- state
  const S = {
    cfg: null, ws: null, up: false,
    sessions: new Map(),   // n -> session
    current: 0, selected: null, orchestrator: true,
    orca: false, orcaAgents: [],  // driver = "orca": Orca's own chats and bots (vibe_orca), not AirVibe's sessions
    feed: [], toolCounts: new Map(), pending: new Map(),  // pending: n -> texts session 0 handed to it
    packets: [],          // dispatch / report animations on the graph
    range: 10 * 60,       // gantt window, seconds (0 = everything)
    sessView: 'live',     // the session list: running now, or every past one (to continue in a terminal)
    history: [],
    settings: null,
  };
  const nowS = () => Date.now() / 1000;
  const color = (n) => `var(--s${((n % 8) + 8) % 8})`;
  const sessName = (n) => (n === 0 && S.orchestrator ? `#0 ${t.orch}` : `#${n}`);
  function sess(n) {
    if (!S.sessions.has(n)) S.sessions.set(n, { n, state: 'idle', task: '', summary: '', tool: '', worktree: '', queued: 0, assigned: 0, sid: '', cost: 0, tokens: 0, ok: undefined, turns: [], tools: 0 });
    return S.sessions.get(n);
  }
  const lastTurn = (s) => s.turns[s.turns.length - 1];
  const fmtClock = (ts) => { const d = new Date(ts * 1000); return d.toTimeString().slice(0, 8); };
  const fmtDur = (sec) => { sec = Math.max(0, Math.round(sec)); const m = Math.floor(sec / 60); return m ? `${m}m${String(sec % 60).padStart(2, '0')}s` : `${sec}s`; };
  const money = (v) => '$' + (v || 0).toFixed(v >= 1 ? 2 : 3);
  const fmtTok = (n) => (n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : n >= 1e3 ? Math.round(n / 1e3) + 'k' : String(n || 0)) + ' ' + t.tok;
  // on a subscription total_cost_usd is only the API-price equivalent: tokens and the plan's limits are what count
  const isApi = () => S.billing === 'api';
  const fmtReset = (sec) => { const d = new Date(sec * 1000); return d.toLocaleString(navigator.language, { weekday: 'short', hour: '2-digit', minute: '2-digit' }); };
  function boardState(s) {
    if (s.state === 'working') return 'working';
    if (s.asking) return 'asking';
    if (s.queued) return 'queued';
    if (s.ok === false) return 'failed';
    if (s.ok === true) return 'done';
    return s.state === 'idle' ? 'idle' : s.state;
  }
  const STATE_IC = { asking: '❓', idle: '○', working: '◌', done: '✓', failed: '✕', queued: '⏳', listening: '●', transcribing: '…' };
  function pill(state, n) {
    const p = el('span', 'pill ' + state); if (n != null) p.style.setProperty('--sc', color(n));
    p.append(el('span', 'ic', STATE_IC[state] || '•'), document.createTextNode(t.st[state] || state));
    return p;
  }
  const TOOL_IC = { Bash: '⌘', PowerShell: '⌘', Read: '📄', Write: '✎', Edit: '✎', MultiEdit: '✎', NotebookEdit: '✎', Grep: '🔍', Glob: '🔍',
    WebFetch: '🌐', WebSearch: '🌐', Task: '🤖', Agent: '🤖', TodoWrite: '☑', Skill: '✦' };
  const toolIc = (name) => TOOL_IC[name] || (name.startsWith('mcp__') ? '🔌' : '•');
  const shortTool = (name) => (name.startsWith('mcp__') ? name.split('__').slice(1).join('·') : name);

  // ---------------------------------------------------------------- events
  function feed(ev, kind, icon, html) {
    S.feed.push({ ts: ev.ts || nowS(), kind, icon, parts: html });
    if (S.feed.length > 400) S.feed.splice(0, S.feed.length - 400);
  }
  function onVibe(ev) {
    const ts = ev.ts || nowS();
    const n = ev.agent;
    switch (ev.type) {
      case 'vibe_board': {
        S.current = ev.current; if (ev.orchestrator !== undefined) S.orchestrator = ev.orchestrator;
        if (ev.driver) setOrca(ev.driver === 'orca');
        const seen = new Set();
        (ev.agents || []).forEach((a) => {
          const s = sess(a.agent); seen.add(a.agent);
          Object.assign(s, { state: a.state, task: a.task || '', summary: a.summary || '', tool: a.tool || '', worktree: a.worktree || '',
            queued: a.queued || 0, assigned: a.assigned || 0, ok: a.ok, asking: a.asking || '' });
        });
        for (const k of [...S.sessions.keys()]) if (!seen.has(k) && !S.sessions.get(k).turns.length) S.sessions.delete(k);
        if (S.selected == null || !S.sessions.has(S.selected)) S.selected = S.sessions.has(S.current) ? S.current : (S.sessions.keys().next().value ?? null);
        break;
      }
      case 'vibe_user': {
        if (n == null) return;
        const s = sess(n);
        let src = 'user';
        if (n === 0 && ev.text.startsWith('[report from')) src = 'report';
        else { const p = S.pending.get(n) || []; const i = p.indexOf(ev.text); if (i >= 0) { p.splice(i, 1); src = 'orch'; } }
        s.turns.push({ src, text: ev.text, images: ev.images || 0, t0: ts, t1: null, tools: [], reply: '', ok: undefined, ms: 0, cost: 0 });
        if (s.turns.length > 60) s.turns.shift();
        if (src === 'user') feed(ev, '', '›', [[t.you, null], ' → ', [sessName(n), n], ' ' + clip(ev.text, 80)]);
        break;
      }
      case 'vibe_tool': {
        if (n == null) return;
        const s = sess(n); const tr = lastTurn(s);
        if (tr) tr.tools.push({ name: ev.name, detail: ev.detail || '', ts });
        s.tools += 1;
        S.toolCounts.set(ev.name, (S.toolCounts.get(ev.name) || 0) + 1);
        break;
      }
      case 'vibe_text': { if (n == null) return; const tr = lastTurn(sess(n)); if (tr && tr.t1 == null) tr.reply = ev.text; break; }
      case 'vibe_done': {
        if (n == null) return;
        const s = sess(n); const tr = lastTurn(s);
        // Claude Code reports the session's running total: the turn cost is what it added
        const total = ev.cost_usd || 0;
        if (tr) Object.assign(tr, { t1: ts, reply: ev.result, ok: ev.ok !== false, ms: ev.ms || 0, cost: Math.max(0, total - s.cost), tokens: ev.tokens || 0 });
        s.tokens += ev.tokens || 0;
        s.cost = Math.max(s.cost, total);
        feed(ev, ev.ok === false ? 'bad' : 'ok', ev.ok === false ? '✕' : '✓', [[sessName(n), n], ' ' + (ev.ok === false ? t.failEv : t.doneEv) + (ev.ms ? ` · ${fmtDur(ev.ms / 1000)}` : '')]);
        break;
      }
      case 'vibe_error': {
        const s = n != null ? sess(n) : null; const tr = s && lastTurn(s);
        if (tr && tr.t1 == null) Object.assign(tr, { t1: ts, ok: false, reply: (tr.reply ? tr.reply + '\n\n' : '') + '⚠ ' + ev.error });
        feed(ev, 'bad', '⚠', [[n != null ? sessName(n) : NAME, n], ' ' + clip(ev.error || '', 100)]);
        break;
      }
      case 'vibe_dispatch': {
        if (!S.pending.has(ev.to)) S.pending.set(ev.to, []);
        S.pending.get(ev.to).push(ev.text);
        S.packets.push({ from: ev.from, to: ev.to, t0: performance.now(), kind: 'dispatch' });
        feed(ev, ev.queued ? 'queued' : '', ev.queued ? '⏳' : '➜', [[sessName(ev.from), ev.from], ` ${ev.queued ? t.queuedTo : t.dispatch} `, [sessName(ev.to), ev.to], ' ' + ev.task]);
        break;
      }
      case 'vibe_report': {
        S.packets.push({ from: ev.from, to: ev.to, t0: performance.now(), kind: 'report' });
        feed(ev, ev.ok ? 'ok' : 'bad', '↩', [[sessName(ev.from), ev.from], ` ${t.reported} → `, [sessName(ev.to), ev.to], ' ' + ev.task]);
        break;
      }
      case 'vibe_ask': feed(ev, 'queued', '❓', [[ev.agent != null ? sessName(ev.agent) : (ev.who || 'Orca'), ev.agent], ' ' + ev.text]); break;
      case 'vibe_orca': S.orcaAgents = ev.agents || []; setOrca(true); break;
      case 'vibe_decisions': case 'vibe_status': feed(ev, '', ev.type === 'vibe_status' ? 'ⓘ' : '❓', [['Orca', null], ' ' + ev.text]); break;
      case 'vibe_answered': feed(ev, ev.sent ? 'ok' : '', ev.sent ? '↩' : 'ⓘ', [[t.you, null], ' ' + ev.text]); break;
      case 'vibe_restore': feed(ev, ev.count ? 'queued' : 'ok', '↻', [[NAME, null], ' ' + ev.text]); break;
      case 'vibe_budget': feed(ev, 'queued', '⚠', [[NAME, null], ' ' + ev.text]); break;
      case 'vibe_undo': feed(ev, ev.files && ev.files.length ? 'ok' : '', '↶', [[ev.agent != null ? sessName(ev.agent) : NAME, ev.agent], ' ' + ev.text + (ev.files && ev.files.length ? ' · ' + ev.files.map((f) => f.split(/[\\/]/).pop()).join(', ') : '')]); break;
      case 'vibe_dictated': feed(ev, ev.ok === false ? 'bad' : '', '✎', [[t.you, null], (ev.rewrite ? ' ✎↺ ' : ' ✎ ') + clip(ev.text, 90) + (ev.cancelled ? ' ✕' : ev.reason ? ` (${ev.reason})` : '')]); break;
      case 'vocab_proposed': feed(ev, ev.learned ? 'ok' : 'queued', 'Aa', [[NAME, null], ` ${ev.wrong} → ${ev.right}` + (ev.learned ? '' : ` (${ev.count}/${ev.repeat})`)]); if (!$('vocab').hidden) loadVocab(); break;
      case 'vocab_changed': if (!$('vocab').hidden) renderVocab(ev); break;
      case 'vibe_session': if (n != null) sess(n).sid = ev.id; if (ev.billing) S.billing = ev.billing; break;
      case 'vibe_limits': S.limits = ev; break;
      case 'vibe_settings': S.settings = { ...(S.settings || {}), workdir: ev.workdir, permission_mode: ev.permission_mode }; renderWhere(); break;
      default: return;
    }
    dirty();
  }
  const clip = (s, n) => { s = String(s || '').replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n) + '…' : s; };

  function onEvent(ev) {
    if (!ev || !ev.type) return;
    if (ev.type === 'dictate_verbatim') { setVerbatim(ev.on); return; }
    if (ev.type.startsWith('vibe_') || ev.type.startsWith('vocab_')) onVibe(ev);
  }

  // ---------------------------------------------------------------- render scheduling
  let pending = false;
  function dirty() { if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; if (!held) render(); }); } }
  // the mouse is down: redrawn when it is up again, so a click is not lost while many sessions report
  let held = false;
  window.addEventListener('pointerdown', () => { held = true; });
  ['pointerup', 'pointercancel', 'blur'].forEach((type) => window.addEventListener(type, () => {
    if (held) setTimeout(() => { held = false; dirty(); });  // after the click
  }));
  function render() {
    tip.hidden = true;  // the node under the pointer is about to be replaced
    renderVibe();
  }

  // ---------------------------------------------------------------- vibe: stat tiles
  function kpi(box, items) {
    box.textContent = '';
    items.forEach(([k, v, u, accent, frac, sub, tipText]) => {
      const d = el('div', 'kpi'); d.append(el('div', 'k', k));
      if (tipText) tipOn(d, () => tipText);
      const vv = el('div', 'v', String(v)); if (u) vv.append(el('span', 'u', u)); d.append(vv);
      if (accent) { const b = el('div', 'bar'); b.style.setProperty('--accent', accent); b.style.width = Math.round(Math.max(0.04, Math.min(1, frac ?? 1)) * 100) + '%'; d.append(b); }
      if (sub) d.append(el('div', 'sub', sub));
      box.append(d);
    });
  }
  function usageTile(cost, tokens) {  // the last stat tile: money on an API key, the plan's limits on a subscription
    if (isApi()) return [t.kCost, money(cost), '', 'var(--s6)', 1, fmtTok(tokens)];
    const w = (S.limits && S.limits.windows) || {};
    const d7 = w.seven_day; const h5 = w.five_hour;
    const pct = (x) => (x && x.utilization != null ? Math.round(x.utilization * 100) + '%' : '—');
    const top = Math.max(d7 ? d7.utilization || 0 : 0, h5 ? h5.utilization || 0 : 0);
    const warn = top >= 0.75;
    const sub = [d7 && d7.resets_at ? `${t.w7} ${t.resets} ${fmtReset(d7.resets_at)}` : '', fmtTok(tokens)].filter(Boolean).join(' · ');
    const tipText = [
      t.notCost,
      `${t.w5}: ${pct(h5)}${h5 && h5.resets_at ? ' · ' + t.resets + ' ' + fmtReset(h5.resets_at) : ''}`,
      `${t.w7}: ${pct(d7)}${d7 && d7.resets_at ? ' · ' + t.resets + ' ' + fmtReset(d7.resets_at) : ''}`,
      `${t.apiEq}: ${money(cost)}`,
      warn ? '⚠ ' + t.limitWarn : '',
    ].filter(Boolean).join('\n');
    return [(warn ? '⚠ ' : '') + t.kLimit, `${t.w7} ${pct(d7)}`, ` · ${t.w5} ${pct(h5)}`, warn ? 'var(--warning)' : 'var(--s6)', top, sub, tipText];
  }
  function renderVibe() {
    const all = [...S.sessions.values()];
    const turns = all.flatMap((s) => s.turns);
    const running = all.filter((s) => s.state === 'working').length;
    const queued = all.reduce((a, s) => a + (s.queued || 0), 0);
    const done = turns.filter((x) => x.ok === true).length;
    const failed = turns.filter((x) => x.ok === false).length;
    const tools = [...S.toolCounts.values()].reduce((a, b) => a + b, 0);
    const cost = all.reduce((a, s) => a + s.cost, 0);
    kpi($('vKpis'), [
      [t.kRunning, running, `/ ${all.length || 0}`, 'var(--s0)', all.length ? running / all.length : 0],
      [t.kQueued, queued, '', 'var(--warning)', queued ? 1 : 0],
      [t.kDone, done, '', 'var(--good)', done + failed ? done / (done + failed) : 0],
      [t.kFailed, failed, '', 'var(--critical)', done + failed ? failed / (done + failed) : 0],
      [t.kTools, tools, '', 'var(--s2)', 1],
      usageTile(cost, all.reduce((a, s) => a + s.tokens, 0)),
    ]);
    renderGraph(); renderSessions(); renderDetail(); renderFeed(); renderTools(); renderGantt();
    const key = [...S.sessions.keys()].join(',') + '|' + S.orchestrator + '|' + S.orca;
    if (key !== targetsKey) { targetsKey = key; renderTargets(); }
  }

  // ---------------------------------------------------------------- vibe: dispatch graph
  // Many sessions: the ones that ask, work or wait first, then by number.
  const RANK = { asking: 0, working: 1, queued: 2 };
  const rank = (s) => RANK[boardState(s)] ?? 3;
  const GRAPH_ROW = 4; const GRAPH_MAX = 12;  // full size up to one row; past it smaller nodes in two rows
  function layout() {
    const ns = [...S.sessions.keys()].sort((a, b) => a - b);
    const pos = new Map();
    if (!ns.length) return pos;
    const hasOrch = S.orchestrator && ns.includes(0);
    const workers = ns.filter((n) => !(hasOrch && n === 0));
    if (hasOrch) pos.set(0, { x: 200, y: 52 });
    const y = hasOrch ? 182 : 125;
    if (workers.length > GRAPH_ROW) {
      // the sessions drawn: those that move, the one selected, then the ones that finished last
      const last = (n) => { const tr = lastTurn(S.sessions.get(n)); return tr ? tr.t1 ?? tr.t0 : 0; };
      const key = (n) => (rank(S.sessions.get(n)) < 3 ? rank(S.sessions.get(n)) : n === S.selected ? 3 : 4);
      const drawn = workers.slice().sort((a, b) => key(a) - key(b) || last(b) - last(a) || a - b).slice(0, GRAPH_MAX).sort((a, b) => a - b);
      const cols = Math.min(drawn.length, GRAPH_MAX / 2);
      drawn.forEach((n, i) => {
        const row = Math.floor(i / cols); const inRow = Math.min(cols, drawn.length - row * cols);
        pos.set(n, { x: 200 + 64 * (i % cols - (inRow - 1) / 2), y: (hasOrch ? 152 : 95) + 56 * row, k: 0.64 });
      });
      return pos;
    }
    const w = Math.min(320, 110 * Math.max(1, workers.length - 1));
    workers.forEach((n, i) => pos.set(n, { x: workers.length === 1 ? 200 : 200 - w / 2 + (w * i) / (workers.length - 1), y }));
    return pos;
  }
  function renderGraph() {
    const g = $('graph'); g.textContent = '';
    const pos = layout();
    if (!pos.size) { g.append(sv('text', { x: 200, y: 125, 'text-anchor': 'middle', class: 't2', 'font-size': 12 }, t.noSessions.split('。')[0].split('.')[0])); return; }
    const defs = sv('defs');
    const glow = sv('filter', { id: 'glow', x: '-50%', y: '-50%', width: '200%', height: '200%' });
    glow.append(sv('feGaussianBlur', { stdDeviation: 4, result: 'b' }));
    const mg = sv('feMerge'); mg.append(sv('feMergeNode', { in: 'b' }), sv('feMergeNode', { in: 'SourceGraphic' })); glow.append(mg);
    defs.append(glow); g.append(defs);
    const orch = S.orchestrator && pos.has(0) ? pos.get(0) : null;
    if (orch) {
      for (const [n, p] of pos) {
        if (n === 0) continue;
        const s = S.sessions.get(n);
        const live = s.state === 'working' && (s.assigned || 0) > 0;
        const path = sv('path', { d: `M${orch.x},${orch.y + 26} C${orch.x},${orch.y + 80} ${p.x},${p.y - 80} ${p.x},${p.y - 26 * (p.k || 1)}`, class: 'edge' + (live ? ' live' : '') });
        if (live) path.style.stroke = color(n);
        g.append(path);
      }
    }
    for (const [n, p] of pos) {
      const s = S.sessions.get(n); const st = boardState(s);
      const grp = sv('g', { transform: `translate(${p.x},${p.y}) scale(${p.k || 1})`, style: 'cursor:pointer' });
      const ring = sv('circle', { r: 31, fill: 'none', stroke: color(n), 'stroke-width': 2, class: 'node-ring ' + (st === 'working' ? 'working' : ''), opacity: st === 'working' ? 0.6 : 0 });
      if (st === 'working') ring.setAttribute('filter', 'url(#glow)');
      const body = sv('circle', { r: 25, fill: '#191919', stroke: color(n), 'stroke-width': n === S.selected ? 3 : 1.5 });
      grp.append(ring, body, sv('text', { 'text-anchor': 'middle', y: 6, 'font-size': 17, 'font-weight': 700 }, String(n)));
      // state badge: icon + color (status steps), never color alone
      const bc = { done: 'var(--good)', failed: 'var(--critical)', queued: 'var(--warning)', asking: 'var(--warning)', working: color(n) }[st];
      if (bc) {
        grp.append(sv('circle', { cx: 19, cy: -19, r: 8, fill: bc, stroke: '#191919', 'stroke-width': 2 }));
        grp.append(sv('text', { x: 19, y: -15.5, 'text-anchor': 'middle', 'font-size': 10, 'font-weight': 700, fill: st === 'queued' || st === 'asking' ? '#0b0b0b' : '#fff' }, st === 'working' ? '•' : st === 'asking' ? '?' : STATE_IC[st]));
      }
      const label = n === 0 && S.orchestrator ? t.orch : (t.st[st] || st);
      const isOrch = n === 0 && S.orchestrator;  // the orchestrator's edges leave downwards: its label goes above
      if (!p.k) grp.append(sv('text', { 'text-anchor': 'middle', y: isOrch ? -36 : 43, 'font-size': 11, class: 't2' }, label));
      if (s.queued && !p.k) grp.append(sv('text', { 'text-anchor': 'middle', y: 56, 'font-size': 10, fill: 'var(--warning)' }, `+${s.queued} ${t.queuedN}`));
      grp.addEventListener('click', () => { S.selected = n; dirty(); });
      tipOn(grp, () => `${sessName(n)} · ${t.st[st] || st}\n${s.task || ''}${s.tool ? '\n› ' + s.tool : ''}`);
      g.append(grp);
    }
    if (S.sessions.size > pos.size) {  // the rest is counted; the list has them all
      const n = S.sessions.size - pos.size;
      const more = sv('text', { x: 394, y: 244, 'text-anchor': 'end', 'font-size': 12, class: 't2' }, `+${n}`);
      tipOn(more, () => t.graphMore.replace('{n}', n)); g.append(more);
    }
    // packets travelling along the edges (dispatch: 0 → worker, report: worker → 0)
    const now = performance.now();
    S.packets = S.packets.filter((k) => now - k.t0 < 1400);
    S.packets.forEach((k) => {
      const a = pos.get(k.from); const b = pos.get(k.to); if (!a || !b) return;
      const u = Math.min(1, (now - k.t0) / 1100); const e = u < 0.5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2;
      const down = a.y < b.y;
      const p0 = { x: a.x, y: a.y + (down ? 26 : -26) }; const p3 = { x: b.x, y: b.y + (down ? -26 : 26) };
      const p1 = { x: p0.x, y: p0.y + (down ? 54 : -54) }; const p2 = { x: p3.x, y: p3.y + (down ? -54 : 54) };
      const bz = (q) => (1 - e) ** 3 * p0[q] + 3 * (1 - e) ** 2 * e * p1[q] + 3 * (1 - e) * e * e * p2[q] + e ** 3 * p3[q];
      const c = k.kind === 'dispatch' ? color(k.to) : color(k.from);
      g.append(sv('circle', { cx: bz('x'), cy: bz('y'), r: 5, fill: c, filter: 'url(#glow)' }));
    });
  }
  function animate() {  // frame by frame only while a hand-off is travelling; CSS does the rest
    if (S.packets.length && document.body.classList.contains('tab-vibe')) renderGraph();
    requestAnimationFrame(animate);
  }

  // ---------------------------------------------------------------- vibe: session list
  function renderSessTabs() {
    const box = $('sessTabs'); box.textContent = '';
    [['live', t.sLive], ['history', t.sHist]].forEach(([v, label]) => {
      const b = el('button', null, label); b.type = 'button'; b.setAttribute('aria-pressed', String(S.sessView === v));
      b.addEventListener('click', () => { S.sessView = v; renderSessTabs(); if (v === 'history') loadHistory(); else dirty(); });
      box.append(b);
    });
  }
  async function loadHistory() {
    try { S.history = (await api('GET', '/vibe/history')).sessions || []; } catch (e) { S.history = []; console.error(e); }
    dirty();
  }
  const ago = (sec) => { const d = Math.max(0, nowS() - sec); return d < 3600 ? Math.round(d / 60) + 'm' : d < 86400 ? Math.round(d / 3600) + 'h' : Math.round(d / 86400) + 'd'; };
  function renderHistory(box) {
    if (!S.history.length) { box.append(el('div', 'empty', t.noHist)); return; }
    S.history.forEach((h) => {
      const row = el('div', 'sess hist'); row.style.setProperty('--sc', color(h.agent || 0));
      const right = el('span');
      const go = el('button', 'linkbtn', t.resumeIn); go.type = 'button';
      if (h.live || !h.exists) { go.disabled = true; go.title = h.live ? t.liveNote : t.gone; }
      go.addEventListener('click', async () => {
        try { await api('POST', '/vibe/resume', { id: h.id }); go.textContent = t.opened; } catch (e) { go.textContent = '⚠'; go.title = String(e.message || e); }
      });
      right.append(go);
      row.append(el('span', 'stripe'), el('span', 'name', `#${h.agent} · ${ago(h.last)}`), right);
      row.append(el('span', 'task', h.task || t.untitled));
      const meta = el('span', 'meta');
      meta.append(el('span', 'mono', (h.cwd || '').split(/[\\/]/).slice(-2).join('/')), el('span', 'mono', h.id.slice(0, 8)));
      if (h.live) meta.append(el('span', 'badge', t.live));
      row.append(meta); row.title = h.cwd || '';
      box.append(row);
    });
  }
  function renderOrcaAgents(box) {  // Orca mode: every chat and bot Orca has open, with its state
    const order = { asking: 0, working: 1, done: 2, idle: 3 };
    if (!S.orcaAgents.length) { box.append(el('div', 'empty', t.noSessions)); return; }
    S.orcaAgents.slice().sort((a, b) => (order[a.state] ?? 4) - (order[b.state] ?? 4)).forEach((a) => {
      const b = el('button', 'sess' + (a.n != null && a.n === S.selected ? ' sel' : '')); b.type = 'button';
      if (a.n != null) b.style.setProperty('--sc', color(a.n));
      const right = el('span'); right.append(pill(a.state, a.n));
      b.append(el('span', 'stripe'), el('span', 'name', (a.kind === 'bot' ? '◆ ' : '') + a.name + (a.n != null ? ` · #${a.n}` : '')), right);
      b.append(el('span', 'task', a.last || '—'));
      if (a.n != null) b.addEventListener('click', () => { S.selected = a.n; dirty(); });
      else b.disabled = true;  // not talked to through AirVibe yet: its run is in Orca's window
      box.append(b);
    });
  }
  function renderSessions() {
    const box = $('sessions'); const at = box.scrollTop; box.textContent = '';
    if (S.orca) { renderOrcaAgents(box); return; }
    if (S.sessView === 'history') { renderHistory(box); return; }
    const many = S.sessions.size > GRAPH_MAX;
    const list = [...S.sessions.values()].sort((a, b) => (many ? rank(a) - rank(b) : 0) || a.n - b.n);
    if (!list.length) { box.append(el('div', 'empty', t.noSessions)); return; }
    list.forEach((s) => {
      const st = boardState(s);
      const b = el('button', 'sess' + (s.n === S.selected ? ' sel' : '')); b.type = 'button';
      b.style.setProperty('--sc', color(s.n));
      const tr = lastTurn(s);
      const head = el('span', 'name', sessName(s.n));
      const right = el('span'); right.append(pill(st, s.n));
      b.append(el('span', 'stripe'), head, right);
      b.append(el('span', 'task', s.task || s.summary || '—'));
      if (st === 'working' && s.tool) b.append(el('span', 'step', '› ' + s.tool));
      const meta = el('span', 'meta');
      meta.append(el('span', null, `${s.turns.length} ${t.turns}`), el('span', null, `${s.tools} ${t.toolsN}`), el('span', null, isApi() ? money(s.cost) : fmtTok(s.tokens)));
      if (tr && tr.t1 == null) { const lv = el('span', 'mono live-time'); lv.dataset.t0 = tr.t0; lv.textContent = fmtDur(nowS() - tr.t0); meta.append(lv); }
      if (s.queued) meta.append(el('span', 'badge', `${s.queued} ${t.queuedN}`));
      if (s.worktree) meta.append(el('span', 'mono', '⎇ ' + s.worktree));
      b.append(meta);
      b.addEventListener('click', () => { S.selected = s.n; dirty(); });
      box.append(b);
    });
    box.scrollTop = at;  // a long list stays where it was scrolled to
  }
  function renderLiveTimes() {
    /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('.live-time')).forEach((x) => { x.textContent = fmtDur(nowS() - Number(x.dataset.t0)); });
  }

  // ---------------------------------------------------------------- vibe: one session's whole run
  let lastDetailKey = '';
  function renderDetail() {
    const head = $('detailHead'); const box = $('detail');
    const s = S.selected != null ? S.sessions.get(S.selected) : null;
    head.textContent = ''; head.style.setProperty('--sc', s ? color(s.n) : 'var(--axis)');
    if (!s) { box.textContent = ''; box.append(el('div', 'empty', t.noSessions)); return; }
    const dot = el('span', 'dot'); dot.style.background = color(s.n);
    head.append(dot, el('span', 'nm', sessName(s.n)), pill(boardState(s), s.n));
    if (s.worktree) head.append(el('span', 'muted mono small', '⎇ ' + s.worktree));
    head.append(el('span', 'spacer'));
    if (s.sid) head.append(el('span', 'sid', s.sid.slice(0, 8)));
    if (s.worktree && !S.orca) {  // a parallel session in its own git worktree: review and merge its changes
      const db = el('button', 'linkbtn', t.diffBtn); db.type = 'button';
      db.addEventListener('click', () => showDiff(s.n));
      head.append(db);
    }
    const ov = el('button', 'linkbtn', t.onOverlay); ov.type = 'button';
    ov.addEventListener('click', () => api('POST', '/vibe/select', { agent: s.n }).catch(() => {}));
    head.append(ov);
    if (s.sid && !S.orca) {  // an Orca chat continues in Orca, not with claude --resume
      const rb = el('button', 'linkbtn', t.resume); rb.type = 'button';
      rb.addEventListener('click', async () => {
        const cwd = (S.settings && S.settings.workdir) || '.';
        try { await navigator.clipboard.writeText(`cd "${cwd}"; claude --resume ${s.sid}`); rb.textContent = t.copied; } catch { /* ignore */ }
      });
      head.append(rb);
    }
    if (diffOf === s.n) return;  // the diff view stays until Back
    // keep the scroll position unless the user is at the bottom (then follow the run)
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
    const key = s.n + ':' + s.turns.length;
    box.textContent = '';
    box.style.setProperty('--sc', color(s.n));
    if (!s.turns.length) { box.append(el('div', 'empty', t.noTurns)); return; }
    s.turns.forEach((tr, i) => box.append(renderTurn(s, tr, i === s.turns.length - 1)));
    if (atBottom || key !== lastDetailKey) box.scrollTop = box.scrollHeight;
    lastDetailKey = key;
  }
  let diffOf = null;  // the session whose worktree diff is shown instead of its run
  async function showDiff(n) {
    diffOf = n; const box = $('detail'); box.textContent = '';
    let d;
    try { d = await api('GET', '/vibe/diff?agent=' + n); } catch (e) { box.append(el('div', 'empty', String(e.message || e))); return; }
    box.textContent = '';
    const bar = el('div', 'diffbar');
    const back = el('button', 'linkbtn', t.back); back.type = 'button'; back.addEventListener('click', () => { diffOf = null; lastDetailKey = ''; dirty(); });
    bar.append(back, el('span', 'mono small muted', `${d.branch || ''} → ${d.base || ''}`));
    box.append(bar);
    if (!d.found || !d.files || !d.files.length) { box.append(el('div', 'empty', t.noDiff)); return; }
    const files = el('div', 'dfiles');
    d.files.forEach((f) => { const r = el('div', 'dfile'); r.append(el('span', 'mono', f.path), el('span', 'add', f.added == null ? '' : '+' + f.added), el('span', 'del', f.removed == null ? '' : '-' + f.removed)); files.append(r); });
    box.append(files);
    const mb = el('button', 'mergebtn', t.merge.replace('{base}', d.base)); mb.type = 'button';
    const msg = el('span', 'small');
    mb.addEventListener('click', async () => {
      mb.disabled = true; msg.textContent = t.merging;
      try {
        const r = await api('POST', '/vibe/merge', { agent: n });
        msg.textContent = r.ok ? t.merged.replace('{base}', r.into).replace('{commit}', r.commit) : t.mergeFail + r.error + (r.conflicts && r.conflicts.length ? ' · ' + t.conflicts + r.conflicts.join(', ') : '');
      } catch (e) { msg.textContent = t.mergeFail + String(e.message || e); }
      mb.disabled = false;
    });
    const act = el('div', 'diffbar'); act.append(mb, msg); box.append(act);
    const pre = el('pre', 'patch');
    (d.patch || '').split('\n').forEach((ln) => {
      const cls = ln.startsWith('+++') || ln.startsWith('---') ? 'fh' : ln.startsWith('+') ? 'pa' : ln.startsWith('-') ? 'pd' : ln.startsWith('@@') ? 'hk' : ln.startsWith('diff ') ? 'fh' : '';
      pre.append(el('span', cls, ln + '\n'));
    });
    box.append(pre);
  }
  const openAsks = new Set();
  function renderTurn(s, tr, last) {
    const d = el('div', 'turn ' + tr.src); d.style.setProperty('--sc', color(s.n));
    const th = el('div', 'th');
    const src = tr.src === 'report' ? '↩ ' + t.report : tr.src === 'orch' ? '➜ ' + t.fromOrch : '› ' + t.you;
    th.append(el('span', 'src', src), el('span', 'mono', fmtClock(tr.t0)));
    if (tr.images) th.append(el('span', null, '📷×' + tr.images));
    d.append(th);
    const ask = el('div', 'ask' + (openAsks.has(tr.t0) ? ' open' : ''));
    if (tr.src === 'report') {  // "[report from #2] (done) task: …\nresult: …" (one or several): who, how it ended, what it said
      tr.text.split(/\n\n(?=\[report from #)/).forEach((block) => {
        const m = /^\[report from #(\d+)\] \((\w+)\) task: ([^\n]*)\nresult: ([\s\S]*)$/.exec(block);
        if (!m) { ask.append(el('div', null, block)); return; }
        const n = Number(m[1]); const ok = m[2] === 'done';
        const h = el('div', 'rh');
        const who = el('b', null, sessName(n)); who.style.color = color(n);
        h.append(who, el('span', ok ? 'ok' : 'bad', ok ? ' ✓ ' + t.ok : ' ✕ ' + t.bad), el('span', 'muted', ' · ' + m[3]));
        const body = el('div', 'reply'); renderMd(body, m[4]);
        ask.append(h, body);
      });
    } else ask.textContent = tr.text;
    ask.addEventListener('click', () => { if (openAsks.has(tr.t0)) openAsks.delete(tr.t0); else openAsks.add(tr.t0); ask.classList.toggle('open'); });
    d.append(ask);
    if (tr.tools.length) {
      const ul = el('ul', 'steps');
      const shown = tr.tools.length > 14 ? tr.tools.slice(-14) : tr.tools;
      if (shown !== tr.tools) ul.append(el('li', 'more', t.more.replace('{n}', tr.tools.length - shown.length)));
      shown.forEach((x) => {
        const li = el('li');
        li.append(el('span', 'at', '+' + fmtDur(x.ts - tr.t0)), el('span', null, toolIc(x.name)));
        const tx = el('span'); tx.append(el('span', 'tn', shortTool(x.name)), el('span', 'td', x.detail)); li.append(tx);
        ul.append(li);
      });
      d.append(ul);
    }
    if (tr.reply) { const r = el('div', 'reply' + (tr.t1 == null && last ? ' typing' : '')); renderMd(r, tr.reply); d.append(r); }
    else if (tr.t1 == null) d.append(el('div', 'reply typing'));
    const tf = el('div', 'tf');
    if (tr.t1 != null) {
      tf.append(el('span', tr.ok === false ? 'bad' : 'ok', tr.ok === false ? '✕ ' + t.bad : '✓ ' + t.ok),
        el('span', 'mono', fmtDur(tr.t1 - tr.t0)), el('span', null, `${tr.tools.length} ${t.toolsN}`));
      if (tr.tokens) tf.append(el('span', 'mono', fmtTok(tr.tokens)));
      if (tr.cost && isApi()) tf.append(el('span', 'mono', money(tr.cost)));
      else if (tr.cost) { const c = el('span', 'mono muted', '≈' + money(tr.cost)); c.title = t.apiEq; tf.append(c); }
    } else {
      const lv = el('span', 'mono live-time'); lv.dataset.t0 = tr.t0; lv.textContent = fmtDur(nowS() - tr.t0);
      tf.append(el('span', null, '◌ ' + t.live), lv);
    }
    d.append(tf);
    return d;
  }

  // ---------------------------------------------------------------- vibe: feed and tool bars
  function renderFeed() {
    const box = $('feed'); const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 30;
    box.textContent = '';
    S.feed.slice(-200).forEach((f) => {
      const row = el('div', 'fe ' + f.kind);
      row.append(el('span', 'at', fmtClock(f.ts)), el('span', 'ic', f.icon));
      const tx = el('span', 'tx');
      f.parts.forEach((p) => {
        if (typeof p === 'string') tx.append(document.createTextNode(p));
        else { const w = el('span', 'who', p[0]); if (p[1] != null) w.style.color = color(p[1]); tx.append(w); }
      });
      row.append(tx); box.append(row);
    });
    if (atBottom) box.scrollTop = box.scrollHeight;
  }
  function renderTools() {
    const box = $('tools'); box.textContent = '';
    const rows = [...S.toolCounts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10);
    const max = rows.length ? rows[0][1] : 1;
    $('toolsTotal').textContent = rows.length ? `Σ ${[...S.toolCounts.values()].reduce((a, b) => a + b, 0)}` : '';
    rows.forEach(([name, c]) => {
      const r = el('div', 'hb');
      const nm = el('span', 'n', `${toolIc(name)} ${shortTool(name)}`); nm.title = name;
      const tr = el('div', 'track'); const f = el('div', 'fill'); f.style.width = (100 * c / max) + '%'; tr.append(f);
      r.append(nm, tr, el('span', 'c', String(c)));
      tipOn(r, () => `${name}: ${c}`);
      box.append(r);
    });
  }

  // ---------------------------------------------------------------- vibe: gantt timeline
  function renderRangeButtons() {
    const box = $('ganttRange'); box.textContent = '';
    [[10 * 60, t.minutes.replace('{n}', 10)], [30 * 60, t.minutes.replace('{n}', 30)], [120 * 60, t.minutes.replace('{n}', 120)], [0, t.all]].forEach(([v, label]) => {
      const b = el('button', null, label); b.type = 'button'; b.setAttribute('aria-pressed', String(S.range === v));
      b.addEventListener('click', () => { S.range = v; renderRangeButtons(); dirty(); });
      box.append(b);
    });
  }
  function renderGantt() {
    const g = $('gantt'); const axis = $('ganttAxis'); const at = g.parentElement.scrollTop;
    g.textContent = ''; axis.textContent = '';
    const L = 86; const R = 16; const top = 8; const rowH = 26;
    const now = nowS();
    // many sessions: a row only for the ones that worked in the time shown; the rows scroll, the time axis stays
    const ran = (s) => s.turns.some((x) => !S.range || (x.t1 ?? now) >= now - S.range);
    const rowsN = [...S.sessions.values()].filter((s) => S.sessions.size <= GRAPH_MAX || ran(s)).map((s) => s.n).sort((a, b) => a - b);
    const H = Math.max(84, top + rowsN.length * rowH + 4); g.style.height = H + 'px';
    const W = g.clientWidth || 1000;
    g.setAttribute('viewBox', `0 0 ${W} ${H}`);
    axis.style.width = W + 'px'; axis.setAttribute('viewBox', `0 0 ${W} 22`);
    const first = Math.min(now - 60, ...[...S.sessions.values()].flatMap((s) => s.turns.map((x) => x.t0)));
    const start = S.range ? now - S.range : first;
    const x = (ts) => L + (W - L - R) * Math.max(0, Math.min(1, (ts - start) / Math.max(1, now - start)));
    // ticks: a readable step for the span
    const span = now - start;
    const step = [60, 120, 300, 600, 900, 1800, 3600, 7200].find((s) => span / s <= 8) || 14400;
    for (let tk = Math.ceil(start / step) * step; tk <= now; tk += step) {
      g.append(sv('line', { x1: x(tk), x2: x(tk), y1: top, y2: H, class: 'gridl' }));
      if (x(tk) < W - R - 44) axis.append(sv('text', { x: x(tk), y: 14, 'text-anchor': 'middle', 'font-size': 10, class: 't2' }, fmtClock(tk).slice(0, 5)));  // leave room for "now"
    }
    axis.append(sv('line', { x1: L, x2: W - R, y1: 0.5, y2: 0.5, class: 'axis' }));
    axis.append(sv('text', { x: W - R, y: 14, 'text-anchor': 'end', 'font-size': 10, class: 't2' }, t.now));
    rowsN.forEach((n, i) => {
      const s = S.sessions.get(n); const y = top + i * rowH;
      const lab = sv('text', { x: 8, y: y + 17, 'font-size': 11 }, sessName(n)); g.append(lab);
      g.append(sv('rect', { x: L - 8, y: y + 9, width: 4, height: 10, rx: 2, fill: color(n) }));
      s.turns.forEach((tr) => {
        const t1 = tr.t1 ?? now;
        if (t1 < start) return;
        const x0 = x(tr.t0); const w = Math.max(3, x(t1) - x0 - 2);  // 2px surface gap between neighbours
        const r = sv('rect', { x: x0, y: y + 5, width: w, height: 16, rx: 4, fill: color(n), opacity: tr.t1 == null ? 0.95 : 0.75, class: 'bar-hit' });
        if (tr.ok === false) { r.setAttribute('stroke', 'var(--critical)'); r.setAttribute('stroke-width', 2); }
        g.append(r);
        tr.tools.forEach((tool) => { if (tool.ts >= start) g.append(sv('line', { x1: x(tool.ts), x2: x(tool.ts), y1: y + 7, y2: y + 19, stroke: '#0b0b0b', 'stroke-opacity': 0.55, 'stroke-width': 1 })); });
        const src = tr.src === 'report' ? t.report : tr.src === 'orch' ? t.fromOrch : t.you;
        tipOn(r, () => `${sessName(n)} · ${src} · ${fmtClock(tr.t0)}\n${clip(tr.text, 140)}\n${fmtDur((tr.t1 ?? nowS()) - tr.t0)} · ${tr.tools.length} ${t.toolsN}${tr.t1 == null ? ' · ' + t.live : tr.ok === false ? ' · ✕ ' + t.bad : ' · ✓ ' + t.ok}`);
        r.addEventListener('click', () => { S.selected = n; dirty(); });
      });
    });
    g.parentElement.scrollTop = at;
  }

  // ---------------------------------------------------------------- shared bits
  const tip = $('tip');
  function tipOn(node, text) {
    node.addEventListener('mousemove', (e) => { tip.textContent = text(); tip.hidden = false;
      const x = Math.min(window.innerWidth - tip.offsetWidth - 8, e.clientX + 14); const y = Math.min(window.innerHeight - tip.offsetHeight - 8, e.clientY + 14);
      tip.style.left = x + 'px'; tip.style.top = y + 'px'; });
    node.addEventListener('mouseleave', () => { tip.hidden = true; });
  }
  function mdInline(text, into) {
    text = text.replace(/\\([\\`*_{}[\]()#+\-.!|~>])/g, '$1');  // markdown escapes: "\_\_init\_\_" reads "__init__"
    const re =/(`[^`\n]+`|\*\*[^*\n]+\*\*)/g; let last = 0; let m;
    while ((m = re.exec(text))) {
      if (m.index > last) into.append(document.createTextNode(text.slice(last, m.index)));
      const tok = m[0]; into.append(tok.startsWith('`') ? el('code', null, tok.slice(1, -1)) : el('b', null, tok.slice(2, -2)));
      last = m.index + tok.length;
    }
    if (last < text.length) into.append(document.createTextNode(text.slice(last)));
  }
  function renderMd(box, text) {
    box.textContent = ''; let list = null; let code = null;
    for (const line of String(text || '').split('\n')) {
      if (/^\s*```/.test(line)) { if (code) { box.append(code); code = null; } else { list = null; code = el('pre'); } continue; }
      if (code) { code.append(document.createTextNode((code.textContent ? '\n' : '') + line)); continue; }
      const li = /^\s*(?:[-*•]|\d+[.)])\s+(.*)$/.exec(line);
      if (li) { if (!list) { list = el('ul'); box.append(list); } const item = el('li'); mdInline(li[1], item); list.append(item); continue; }
      list = null;
      const h = /^\s*#{1,6}\s+(.*)$/.exec(line);
      if (h) { const p = el('div', 'md-h'); mdInline(h[1], p); box.append(p); continue; }
      if (!line.trim()) { box.append(el('div', 'md-gap')); continue; }
      const p = el('div', 'md-p' + (/^→ /.test(line) ? ' assign' : '')); mdInline(line, p); box.append(p);
    }
    if (code) box.append(code);
  }
  async function api(method, route, body) {
    const r = await fetch(`http://127.0.0.1:${S.cfg.port}${route}`, { method, headers: { 'x-airvibe-token': S.cfg.token, 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
    if (!r.ok) throw new Error(r.status + ' ' + (await r.text()));
    return r.json();
  }
  function renderWhere() {
    if (S.orca && S.up) { $('where').textContent = t.orcaWhere + (S.settings && S.settings.orca_hub ? ` · ${S.settings.orca_hub}` : ''); return; }
    $('where').textContent = S.settings ? `${S.settings.workdir || '.'} · ${S.settings.permission_mode}` : (S.up ? '' : t.engineOff);
  }
  function setOrca(on) {  // Orca mode hides what only AirVibe's own sessions have (history to resume, worktree merge)
    if (S.orca === on) return;
    S.orca = on; document.body.classList.toggle('orca', on);
    if (on) S.sessView = 'live';
    $('graphHint').textContent = on ? t.orcaHint : t.graphHint;
    $('hSessions').textContent = on ? t.orcaChats : t.sessions;
    $('sessTabs').hidden = on;
    renderWhere(); targetsKey = '';
  }
  function setTab(_tab) {  // one tab in this build
    document.body.classList.add('tab-vibe');
    render();
  }

  // ---------------------------------------------------------------- command box
  let targetsKey = '';
  function renderTargets() {
    const sel = $('cmdTarget'); const keep = sel.value; sel.textContent = '';
    const opts = [['auto', S.orca ? t.tAutoOrca : S.orchestrator ? t.tAuto : t.tTo.replace('{n}', S.current)]];
    if (S.orchestrator && !S.orca) opts.push(['0', t.tSelf]);
    const ns = new Set([1, 2, ...[...S.sessions.keys()].filter((n) => n > 0)]);
    [...ns].sort((a, b) => a - b).forEach((n) => opts.push([String(n), t.tTo.replace('{n}', n)]));
    opts.push(['new', t.tNew]);
    opts.forEach(([v, label]) => { const o = el('option', null, label); o.value = v; sel.append(o); });
    if ([...sel.options].some((o) => o.value === keep)) sel.value = keep;
  }
  $('cmd').addEventListener('submit', (e) => {
    e.preventDefault();
    const text = $('cmdText').value.trim(); if (!text) return;
    const target = $('cmdTarget').value;
    const prefix = target === 'auto' ? '' : target === 'new' ? I18N.t('console.newSession') : `${target}号，`;
    window.airvibe.vibeSend(prefix + text);
    $('cmdText').value = '';
    if (target !== 'auto' && target !== 'new') S.selected = Number(target);
    else if (target === 'auto' && S.orchestrator) S.selected = 0;
  });

  // ---------------------------------------------------------------- connection
  function connect(delay = 0) {
    setTimeout(async () => {
      try { const c = await window.airvibe.config(); if (c && c.token) S.cfg = c; } catch { /* main not ready */ }
      if (!S.cfg || !S.cfg.token) { connect(2000); return; }
      const ws = new WebSocket(`ws://127.0.0.1:${S.cfg.port}/ws?token=${encodeURIComponent(S.cfg.token)}&replay=2000`);
      S.ws = ws;
      ws.onopen = async () => {
        S.up = true; $('dot').className = 'dot up';
        try { setVerbatim((await api('GET', '/vibe/verbatim')).on); } catch { /* older engine */ }
        try { const v = await api('GET', '/vibe/settings'); S.settings = v; S.orchestrator = v.orchestrator !== false; setOrca(v.driver === 'orca'); renderWhere(); renderTargets(); } catch { /* engine without vibe */ }
      };
      ws.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch (err) { console.error(err); } };
      ws.onclose = () => {
        S.up = false; $('dot').className = 'dot'; renderWhere();
        // a reconnect replays the history: start from a clean slate
        S.sessions.clear(); S.feed = []; S.toolCounts.clear(); S.pending.clear();
        connect(Math.min(5000, (delay || 500) * 2));
      };
    }, delay);
  }

  // ---------------------------------------------------------------- shortcuts and voice commands
  // {ptt}, {dictate}, {shot}, {help}: the keys as they are set now (the settings window changes them); a row
  // whose key is not set is left out
  // a key as the engine names it (ctrl_r, shift_l, f14, pause) the way a person reads it: 右 Ctrl / Right Ctrl, F14,
  // Pause; an accelerator such as Ctrl+F12 stays as it is
  function keyLabel(k) {
    const s = String(k || '');
    const side = /^(ctrl|shift|alt|alt_gr|cmd)_(l|r)$/.exec(s);
    const name = (w) => ({ ctrl: 'Ctrl', shift: 'Shift', alt: 'Alt', alt_gr: 'AltGr', cmd: 'Cmd' })[w];
    if (side) return I18N.t(side[2] === 'r' ? 'console.keyRight' : 'console.keyLeft', { key: name(side[1]) });
    if (/^f\d{1,2}$/.test(s)) return s.toUpperCase();
    if (/^[a-z_]+$/.test(s)) return s.split('_').map((w) => w[0].toUpperCase() + w.slice(1)).join(' ');  // pause, caps_lock
    return s;
  }
  async function renderKeys() {
    const now = {};
    try {
      const v = (await api('GET', '/settings')).values;
      Object.assign(now, { ptt: keyLabel(v['vibe.ptt_key']), dictate: keyLabel(v['vibe.dictate_key']),
        shot: v['hotkeys.shot'] || keyLabel(v['vibe.shot_key']), help: v['hotkeys.help'] });
    } catch { /* engine not up: only the fixed keys */ }
    const fill = (text) => text.replace(/\{(\w+)\}/g, (_m, name) => now[name] || '');
    const set = (text) => (text.match(/\{(\w+)\}/g) || []).every((m) => now[m.slice(1, -1)]);
    const box = $('keys'); box.textContent = '';
    I18N.t('console.keys').forEach(([title, rows]) => {
      box.append(el('div', 'kh', title));
      const tb = el('div', 'kt');
      // keys in the fixed-width font; a spoken command (Chinese, kana) in the normal one, which spaces it as text
      rows.filter(([k]) => set(k)).forEach(([k, v]) => {
        const text = fill(k);
        tb.append(el('span', /^[ -~]+$/.test(text) ? 'kk mono' : 'kk', text), el('span', 'kv', v));
      });
      box.append(tb);
    });
  }
  // ---------------------------------------------------------------- words learned from dictation corrections
  const vt = I18N.dict('console.vocab');
  async function loadVocab() {
    try { renderVocab(await api('GET', '/vibe/vocab')); } catch (e) { $('vocab').textContent = String(e.message || e); }
  }
  function renderVocab(v) {
    const box = $('vocab'); box.textContent = '';
    const section = (title, rows, buttons) => {
      box.append(el('div', 'kh', title));
      if (!rows.length) { box.append(el('div', 'empty', '—')); return; }
      rows.forEach((p) => {
        const row = el('div', 'vrow');
        const what = el('span', null, `${p.wrong} → ${p.right} `);
        what.append(el('span', 'muted', (p.count > 1 ? `×${p.count} · ` : '') + (p.heard ? vt.heard : vt.term) + (p.app ? ` · ${p.app}` : '')));
        const btns = el('span', 'vbtns');
        buttons.forEach(([label, action]) => {
          const b = el('button', 'linkbtn', label); b.type = 'button';
          b.addEventListener('click', async () => { try { await api('POST', '/vibe/vocab', { action, key: p.key }); } catch (e) { b.textContent = '⚠'; b.title = String(e.message || e); } loadVocab(); });
          btns.append(b);
        });
        row.append(what, btns); box.append(row);
      });
    };
    if (!(v.candidates || []).length && !(v.learned || []).length) { box.append(el('div', 'empty', vt.none)); return; }
    section(vt.cand, v.candidates || [], [[vt.keep, 'keep'], [vt.dismiss, 'dismiss']]);
    section(vt.learned, v.learned || [], [[vt.forget, 'dismiss']]);
  }
  $('vocabBtn').textContent = vt.btn;
  $('vocabBtn').addEventListener('click', () => { const b = $('vocab'); b.hidden = !b.hidden; $('keys').hidden = true; if (!b.hidden) loadVocab(); });

  // "原样输入": the same switch as the overlay's and the tray's (the engine keeps it in settings.json)
  const vb = I18N.t('console.verbatim');
  $('verbatimBtn').textContent = vb[0]; $('verbatimBtn').title = vb[1];
  function setVerbatim(on) { $('verbatimBtn').setAttribute('aria-pressed', String(Boolean(on))); $('verbatimBtn').classList.toggle('on', Boolean(on)); }
  $('verbatimBtn').addEventListener('click', () => api('POST', '/vibe/verbatim', { on: $('verbatimBtn').getAttribute('aria-pressed') !== 'true' })
    .catch((e) => { $('verbatimBtn').title = String(e.message || e); }));

  $('keysBtn').textContent = I18N.t('console.keysBtn');
  $('keysBtn').addEventListener('click', () => { const b = $('keys'); if (b.hidden) renderKeys(); b.hidden = !b.hidden; $('vocab').hidden = true; });
  window.addEventListener('keydown', (e) => { if (e.key === 'Escape') { $('keys').hidden = true; $('vocab').hidden = true; } });

  // ---------------------------------------------------------------- start
  document.title = I18N.t('console.title');
  $('tabVibe').textContent = t.vibe;
  $('hGraph').textContent = t.graph; $('graphHint').textContent = t.graphHint; $('hSessions').textContent = t.sessions;
  $('hFeed').textContent = t.feed; $('hTools').textContent = t.tools; $('hGantt').textContent = t.gantt;
  $('cmdText').placeholder = t.ph; $('cmdGo').textContent = t.send;
  $('tabVibe').addEventListener('click', () => setTab('vibe'));
  window.airvibe.on('console-tab', (tab) => setTab(tab));
  window.addEventListener('resize', dirty);
  setInterval(() => { $('clock').textContent = new Date().toTimeString().slice(0, 8); renderGantt(); renderLiveTimes(); }, 1000);
  renderRangeButtons(); renderTargets(); renderSessTabs();
  setInterval(() => { if (S.sessView === 'history' && S.up) loadHistory(); }, 30000);
  setTab('vibe');
  connect();
  requestAnimationFrame(animate);
})();
