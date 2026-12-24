// Overlay renderer: connects to the engine's WebSocket and shows the agents, dictation and replies.
(() => {
  // an element of this window's page by id: any, its kind is whatever the HTML has (tools/check_dom_ids.py checks the ids)
  /** @type {(id: string) => any} */
  const $ = (id) => document.getElementById(id);
  const I18N = window.airvibeI18n.forWindow();  // the UI language and its words (app/src/i18n)
  const T = I18N.dict('overlay');
  const t = T;
  const dt = I18N.dict('overlay.dictate');
  const tk = I18N.dict('overlay.talk');
  const ak = I18N.dict('overlay.asks');
  // the Vibe board lists every row that works or waits, and only the newest finished ones (overlay_done_max)
  const dict = { on: false, text: '' };
  function dictLine(text, hint) {  // the dictation line under the overlay; text = '' hides it
    const box = $('dictLive'); box.textContent = '';
    if (!text && !hint) { box.hidden = true; fit(); return; }
    if (text) box.append(document.createTextNode(text));
    if (hint) { const h = document.createElement('span'); h.className = 'hint'; h.textContent = (text ? '\n' : '') + hint; box.append(h); }
    box.hidden = false; fit();
  }
  function dictEvent(ev) {
    if (ev.type === 'vibe_state') {
      if (ev.dictate && ev.state === 'listening') { dict.on = true; dict.text = ''; dictLine('', dt.listening); }
      else if (ev.dictate && ev.state === 'transcribing') dictLine(dict.text, ev.verbatim ? dt.transcribing : (ev.rewrite ? dt.rewriting : dt.polishing) + dt.esc);
      else if (dict.on && !ev.dictate) { dict.on = false; dictLine(''); }
      return;
    }
    if (ev.type === 'vibe_partial') { dict.text = ev.text || ''; dictLine(dict.text, dt.listening); return; }
    if (ev.type === 'vibe_dictated') { dict.on = false; dictLine(''); }
  }

  const ui = { engineUp: false };
  let ws = null;
  let cfg = { port: 0, token: '' };  // main.js sends the port with the token; nothing connects before
  // the overlay's look ([overlay] in the settings window): when Vibe folds into the pill (0 = never)
  const look = { foldMs: 60 * 1000 };
  const miniDrag = { on: false };  // the folded pill's corner grip is held


  // ---- rendering ----
  /**
   * @template {keyof HTMLElementTagNameMap} K
   * @param {K} tag
   * @param {string | null} [cls]
   * @param {string | null} [text]
   * @returns {HTMLElementTagNameMap[K]}
   */
  function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }


  // ---- vibe coding panel ----
  // every session's latest command, steps and reply, so "查看1号" can show session 1 at once; session 0 is the orchestrator
  const vibe = { tools: [], current: 0, views: {}, orca: false, orcaAgents: [], board: null, limit: AirVibeBoard.makeLimit(), sttLoading: false, shown: '', held: false };
  function viewOf(n) { return vibe.views[n] || (vibe.views[n] = { user: '', tools: [], text: '', state: 'idle', result: '' }); }
  // while the speech model loads (the engine's stt_loading; up to a minute on a CPU the first time) idle reads
  // "loading the speech model" and a command waiting for it "waiting for the speech model"
  function stateWord(state) {
    if (vibe.sttLoading && state === 'idle') return t.vibe.loadingModel;
    if (vibe.sttLoading && state === 'transcribing') return t.vibe.waitModel;
    return t.vibe[state] || state;
  }
  function setVState(state) {  // with several sessions the label says whose output this is
    const who = document.body.classList.contains('multi') ? '#' + vibe.current + ' · ' : '';
    vibe.shown = state;
    $('vState').textContent = who + stateWord(state); $('vState').className = 'vstate ' + state;
  }
  function sttLoading(on) {
    vibe.sttLoading = Boolean(on);
    setVState(vibe.shown || 'idle'); miniState(vibe.shown || 'idle');
  }
  // an error in the UI language when the engine names it (ev.code: an agent not installed, signed out, out of quota ...), else
  // the engine's own words
  function errText(ev) {
    const key = `overlay.err.${ev.code}`;
    if (!ev.code || !I18N.t.has(key)) return ev.error;
    const login = `overlay.err.login.${ev.agent_name}`;
    const hint = I18N.t.has(login) ? I18N.t(login) : I18N.t('overlay.err.login.other');
    return I18N.t(key, { name: ev.agent_name || '', command: ev.command || '', detail: ev.detail || '', hint });
  }
  // the steps stay on top of a long reply only where they leave it at least three lines
  const roomForSteps = new ResizeObserver(() => {
    const feed = $('vFeed'); feed.classList.remove('low');  // measured without it: what it shortens would fit and take it off again
    feed.classList.toggle('low', feed.scrollHeight > feed.clientHeight + 1 && feed.clientHeight < $('vTools').offsetHeight + 60);
  });
  ['vFeed', 'vTools', 'vUser', 'vText'].forEach((id) => roomForSteps.observe($(id)));
  // the line over the reply: what was asked, or what finished sessions reported to session 0 (two lines at most until
  // it is clicked; several reports: one line each)
  function paintUser(line) {
    const u = $('vUser'); const reports = window.AirVibeBoard.parseReports(line);
    clearTimeout(vibe.ignTimer);
    vibe.userLine = line;
    u.className = 'vuser' + (reports ? ' report' + (reports.length > 1 ? ' several' : '') : '');
    u.title = reports ? t.reportTip : '';
    if (!reports) { u.textContent = line; return; }
    u.replaceChildren(...reports.map((x) => el('div', x.ok ? '' : 'bad', (x.ok ? t.reportDone : t.reportFailed).replace('{n}', x.n).replace('{text}', () => x.text))));
    if (reports.length > 2) u.children[1].dataset.more = `+${reports.length - 2}`;
  }
  $('vUser').addEventListener('click', () => {
    if ($('vUser').classList.contains('report') && !String(window.getSelection())) { $('vUser').classList.toggle('open'); fit(); }
  });
  function userLine(ev) { return window.AirVibeBoard.parseReports(ev.text) ? ev.text : '› ' + (ev.images ? '📷×' + ev.images + ' ' : '') + ev.text; }
  function paintView() {  // the overlay now shows another session: its last command, steps and reply
    const v = viewOf(vibe.current);
    paintUser(v.user);
    vibe.tools = v.tools;
    $('vTools').textContent = ''; v.tools.slice(-3).forEach((x) => $('vTools').append(el('span', null, x)));
    renderMd($('vText'), v.text);
    setVState(v.state);
    mini.result = v.result; miniState(v.state);
  }
  function boardState(a) {
    if (a.asking && a.state !== 'working') return 'asking';  // a worker stopped to ask the user
    const done = a.state === 'idle' && a.summary && a.ok !== undefined;
    if (a.state === 'idle' && a.queued) return 'queued';  // its task waits for a free session slot
    return a.state === 'idle' ? (done ? (a.ok === false ? 'failed' : 'done') : 'idle') : a.state;
  }
  // An Orca chat's name to show: its whole title (the engine's `name` is cut to 16 characters for speaking, "Rebase and
  // merge…"); a bot's chats go by the bot's name. The width cuts it, with an ellipsis.
  function orcaTitle(a) { return a.kind === 'bot' ? a.name : (a.title || a.name); }
  function moreDone(box, n) {  // the finished rows left off the board: counted; a click opens the console
    if (!n) return;
    const b = el('button', 'vmore', I18N.t('overlay.moreDone', { n })); b.type = 'button';
    b.title = I18N.t('overlay.moreDoneTip');
    b.addEventListener('click', () => window.airvibe.openConsole());
    box.append(b);
  }
  // Orca mode: the board is Orca's own chats and bots with their state (vibe_orca), not AirVibe's sessions
  function renderOrcaBoard() {
    if (vibe.held) return;  // as in renderBoard, which redraws it
    const box = $('vBoard'); box.textContent = '';
    const mbox = $('miniBoard'); mbox.textContent = '';
    const rows = vibe.orcaAgents;
    const order = { asking: 0, working: 1 };
    const multi = rows.length >= 1;
    document.body.classList.toggle('multi', multi);
    // waiting and working first (all of them), then the newest finished ones (done or idle) up to the limit
    const shown = AirVibeBoard.limitFinished(rows, vibe.limit.value(), (a) => a.state === 'asking' || a.state === 'working',
      (a) => a.updated);
    shown.active.sort((a, b) => order[a.state] - order[b.state]);
    [...shown.active, ...shown.finished].forEach((a) => {
      const row = el('button', 'vrow orca' + (a.n != null && a.n === vibe.current ? ' current' : '')); row.type = 'button';
      const name = el('span', 'num', (a.kind === 'bot' ? '◆ ' : '') + orcaTitle(a)); name.title = orcaTitle(a);
      const sum = el('span', 'sum', a.last || ''); sum.title = a.last || '';
      row.append(name, el('span', 'st ' + a.state, t.vibe[a.state] || a.state), sum);
      if (a.n != null) row.addEventListener('click', () => apiPost('/vibe/select', { agent: a.n }).catch(() => {}));
      else row.disabled = true;  // a chat AirVibe has not talked to: open it in Orca
      box.append(row);
      if (a.state === 'working' || a.state === 'asking') {  // the folded pill: only what moves or waits, one line each
        const m = el('div', 'mrow orca');
        m.append(el('span', 'vstate ' + a.state, t.vibe[a.state] || a.state), el('span', 'mtask', orcaTitle(a)));
        mbox.append(m);
      }
    });
    moreDone(box, shown.hidden);
    fit();
  }
  function renderBoard(ev) {
    vibe.board = ev;
    if (vibe.held) return;  // the mouse is down on a row: redrawn when it is up again, so the click is not lost
    vibe.orca = ev.driver === 'orca';
    document.body.classList.toggle('orca', vibe.orca);
    const switched = ev.current !== vibe.current;
    vibe.current = ev.current;
    const box = $('vBoard'); const mbox = $('miniBoard');
    const at = [box.scrollTop, mbox.scrollTop];  // a long list stays where it was scrolled to
    box.textContent = ''; mbox.textContent = '';
    const multi = Boolean(ev.agents && ev.agents.length >= 2);  // the board matters once there are several sessions
    document.body.classList.toggle('multi', multi);
    if (switched) paintView();
    // folded overlay, one session: one line, what it is on
    const cur = (ev.agents || []).find((a) => a.agent === ev.current);
    $('miniTask').textContent = cur ? (cur.task || cur.summary || '') : '';
    $('miniInfo').classList.toggle('empty', !$('miniTask').textContent);
    if (vibe.orca && vibe.orcaAgents.length) { renderOrcaBoard(); return; }
    if (!multi) { fit(); return; }
    // every session that works or waits; of the finished (or never used) ones the newest up to the limit
    const shown = AirVibeBoard.limitFinished(ev.agents, vibe.limit.value(),
      (a) => !['done', 'failed', 'idle'].includes(boardState(a)), (a) => a.ended);
    // what waits on the owner on top, the rest by number
    const asks = (a) => (boardState(a) === 'asking' ? 0 : 1);
    const busy = shown.active.some((a) => boardState(a) !== 'queued');
    [...shown.active, ...shown.finished].sort((a, b) => asks(a) - asks(b) || a.agent - b.agent).forEach((a) => {
      const st = boardState(a);
      const row = el('button', 'vrow' + (a.agent === ev.current ? ' current' : '')); row.type = 'button';
      const num = el('span', 'num', '#' + a.agent);
      if (a.worktree) num.title = 'worktree: ' + a.worktree;
      const sum = el('span', 'sum');
      if (a.task) sum.append(el('b', 'task', a.task));
      const detail = a.state === 'working' && a.tool ? a.tool : a.summary;
      if (detail && detail !== a.task) sum.append(document.createTextNode((a.task ? ' · ' : '') + detail));
      sum.title = [a.task, detail].filter(Boolean).join('\n');
      row.append(num, el('span', 'st ' + st, t.vibe[st] || st), sum);
      row.addEventListener('click', () => apiPost('/vibe/select', { agent: a.agent }).catch(() => {}));
      box.append(row);
      // folded overlay: one line per session, what it is on; the unfolded board above has the steps. Only the
      // ones that work or ask; the finished ones show when nothing else does
      if (busy && ['done', 'failed', 'idle', 'queued'].includes(st)) return;
      const m = el('div', 'mrow' + (a.agent === ev.current ? ' current' : ''));
      m.append(el('span', 'num', '#' + a.agent), el('span', 'vstate ' + st, t.vibe[st] || st),
               el('span', 'mtask', a.task || a.summary || ''));
      // a name cut by the pill's width shows whole on hover (tipCut); one that fits has no tooltip
      mbox.append(m);
    });
    moreDone(box, shown.hidden);
    box.scrollTop = at[0]; mbox.scrollTop = at[1];
    fit();
  }
  $('vBoard').addEventListener('pointerdown', () => { vibe.held = true; });
  ['pointerup', 'pointercancel', 'blur'].forEach((type) => window.addEventListener(type, () => {
    if (!vibe.held) return;
    setTimeout(() => { vibe.held = false; if (vibe.board) renderBoard(vibe.board); });  // after the click
  }));
  // ---- a small markdown renderer for Claude Code's replies (DOM nodes only, never innerHTML) ----
  function mdInline(text, into) {
    // `code` and **bold**; everything else stays text
    const re = /(`[^`\n]+`|\*\*[^*\n]+\*\*)/g;
    let last = 0; let m;
    while ((m = re.exec(text))) {
      if (m.index > last) into.append(document.createTextNode(text.slice(last, m.index)));
      const tok = m[0];
      into.append(tok.startsWith('`') ? el('code', null, tok.slice(1, -1)) : el('b', null, tok.slice(2, -2)));
      last = m.index + tok.length;
    }
    if (last < text.length) into.append(document.createTextNode(text.slice(last)));
  }
  function renderMd(box, text) {
    box.textContent = '';
    const lines = String(text || '').split('\n');
    let list = null; let code = null;
    for (const line of lines) {
      if (/^\s*```/.test(line)) {
        if (code) { box.append(code); code = null; } else { list = null; code = el('pre', 'md-code'); }
        continue;
      }
      if (code) { code.append(document.createTextNode((code.textContent ? '\n' : '') + line)); continue; }
      const li = /^\s*(?:[-*•]|\d+[.)])\s+(.*)$/.exec(line);
      if (li) {
        if (!list) { list = el('ul', 'md-list'); box.append(list); }
        const item = el('li'); mdInline(li[1], item); list.append(item);
        continue;
      }
      list = null;
      const h = /^\s*#{1,6}\s+(.*)$/.exec(line);
      if (h) { const p = el('div', 'md-h'); mdInline(h[1], p); box.append(p); continue; }
      if (!line.trim()) { box.append(el('div', 'md-gap')); continue; }
      const p = el('div', 'md-p'); mdInline(line, p); box.append(p);
    }
    if (code) box.append(code);  // still streaming: show the open block
  }

  // ---- vibe mini: a minute without input (look.foldMs) folds the overlay into a small floating pill; input unfolds it ----
  // `pinned`: folded by hand (缩小, "缩小浮窗"): no auto-fold clock runs and the app keeps it across restarts; whatever
  // unfolded the pill before (the expand button, talking to it, a question waiting) still does, and unpins it
  const mini = { on: false, timer: null, always: false, result: '', pinned: window.airvibe.folded === true };
  const calm = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  function setMini(on, instant) {
    if (mini.on === on) return;
    mini.on = on;
    if (on) placePill();
    if (instant || (calm && calm.matches) || document.visibilityState === 'hidden' || !document.body.classList.contains('mode-vibe')) {
      foldEnd(); document.body.classList.toggle('mini', on);
    } else foldMorph(on);
    if (on && vibe.limit.revert()) redrawBoard();  // a count said by voice lasts until the overlay folds
    fit();
  }
  function noteInput() {  // the user did something: unfold and start the minute again
    clearTimeout(mini.timer);
    if (mini.pinned) { mini.pinned = false; window.airvibe.fold(false); }
    setMini(false);
    if (document.body.classList.contains('mode-vibe') && look.foldMs > 0) mini.timer = setTimeout(() => setMini(true), look.foldMs);
  }
  function foldByHand() {
    clearTimeout(mini.timer);
    if (!mini.pinned) { mini.pinned = true; window.airvibe.fold(true); }
    setMini(true);
  }
  // the side of the window the pill keeps: the one nearest the screen edge the overlay is at (fold.js)
  function placePill() {
    const s = window.screen || /** @type {any} */ ({});
    const side = AirVibeFold.anchorOf({ x: window.screenX, width: window.outerWidth || window.innerWidth },
                                    { x: Number(s.availLeft) || 0, width: s.availWidth });
    for (const a of ['left', 'center', 'right']) document.body.classList.toggle('fold-' + a, a === side);
  }
  // The morph (fold.js): the glass (#foldFrame) goes from the panel's rectangle to the other state's; the panel is
  // laid out as it is, keeps to the frame's left edge and is clipped to it. What is leaving (the body under the bar,
  // the bar's buttons the other state lacks) fades and drifts toward the bar until SPLIT, then the other state is
  // put in place and what it brings fades in. The window does not move; while it runs fit() reports the union.
  const fold = { run: null };
  function foldEnd() { if (fold.run) fold.run.end(); }
  function foldMorph(on) {
    foldEnd();
    const body = document.body; const root = document.documentElement; const panel = $('panel'); const frame = $('foldFrame');
    const timing = AirVibeFold.TIMING[on ? 'collapse' : 'expand']; const ease = AirVibeFold.ease(timing.curve);
    const rect = (e) => { const r = e.getBoundingClientRect(); return { left: r.left, top: r.top, width: r.width, height: r.height }; };
    // what shows, and where its left edge is in the panel (an item that moves between the two bars fades out and in)
    const shown = (box) => new Map([...box.children].filter((e) => e.getClientRects().length)
      .map((e) => [e, e.getBoundingClientRect().left - panel.getBoundingClientRect().left]));
    const a = rect(panel); const barA = shown($('bar')); const bodyA = shown(panel);
    body.classList.toggle('mini', on);  // the other state, measured in the same task: nothing is painted in between
    const b = rect(panel); const barB = shown($('bar')); const bodyB = shown(panel);
    body.classList.toggle('mini', !on);
    bodyA.delete($('bar')); bodyB.delete($('bar'));
    const moved = (x, from, to) => !to.has(x) || Math.abs(to.get(x) - from.get(x)) > 2;
    const going = [...bodyA.keys(), ...[...barA.keys()].filter((x) => moved(x, barA, barB))];
    const coming = [...bodyB.keys(), ...[...barB.keys()].filter((x) => moved(x, barB, barA))];
    const outer = { left: Math.min(a.left, b.left), top: a.top, width: Math.max(a.left + a.width, b.left + b.width) - Math.min(a.left, b.left),
                    height: Math.max(a.height, b.height) };
    const touched = new Set([panel, ...going, ...coming]);
    let swapped = false; let raf = 0; let t0 = null;
    const drift = (e, q) => {  // q: 0 in place .. 1 gone (toward the bar: up and a little smaller)
      e.style.opacity = String(1 - q);
      if (bodyA.has(e) || bodyB.has(e)) { e.style.transform = `translateY(${(-8 * q).toFixed(2)}px) scale(${(1 - 0.02 * q).toFixed(4)})`; e.style.transformOrigin = '50% 0'; }
    };
    const paint = (p, k) => {  // p: the frame's progress, k: the time's
      const f = AirVibeFold.frameAt(a, b, p);
      Object.assign(frame.style, { left: f.left + 'px', top: f.top + 'px', width: f.width + 'px', height: f.height + 'px' });
      const c = AirVibeFold.clipFor(swapped ? b : a, f);
      panel.style.transform = `translateX(${c.dx.toFixed(2)}px)`;
      panel.style.clipPath = `inset(${c.inset.map((v) => v.toFixed(2) + 'px').join(' ')} round 12px)`;
      (swapped ? coming : going).forEach((e) => drift(e, AirVibeFold.goneAt(k)));
    };
    const run = fold.run = {
      outer,
      end() {
        if (fold.run !== run) return;
        fold.run = null; cancelAnimationFrame(raf); clearTimeout(guard);
        if (!swapped) body.classList.toggle('mini', on);
        for (const e of touched) { e.style.opacity = ''; e.style.transform = ''; e.style.transformOrigin = ''; e.style.clipPath = ''; }
        frame.removeAttribute('style'); root.classList.remove('folding');
        fit();
      },
    };
    root.classList.add('folding');
    paint(0, 0);
    const step = (now) => {
      if (fold.run !== run) return;
      if (t0 === null) t0 = now;
      const k = Math.min(1, (now - t0) / timing.ms);
      if (!swapped && k >= AirVibeFold.SPLIT) {
        swapped = true;
        going.forEach((e) => { e.style.opacity = ''; e.style.transform = ''; });
        body.classList.toggle('mini', on);
      }
      paint(ease(k), k);
      if (k < 1) raf = requestAnimationFrame(step); else run.end();
    };
    raf = requestAnimationFrame(step);
    const guard = setTimeout(() => run.end(), timing.ms + 400);  // a window that stops painting still ends in place
  }
  function miniState(state) {  // the pill keeps "done" / "failed" until the next command starts
    if (state === 'done' || state === 'failed') mini.result = state; else if (state === 'working') mini.result = '';
    const s = mini.result || state;
    $('miniState').textContent = stateWord(s); $('miniState').className = 'vstate ' + s;
  }
  // clicks, scrolling or keys on the open panel keep it open (not the pointer passing over: moves are
  // forwarded even while clicks go through); on the pill only the expand button (or talking) unfolds it
  ['pointerdown', 'wheel', 'keydown'].forEach((type) => $('panel').addEventListener(type, () => { if (!mini.on) noteInput(); }, { passive: true }));
  $('btnExpand').addEventListener('click', noteInput);
  $('btnFold').addEventListener('click', foldByHand);
  $('btnFold').title = I18N.t('overlay.foldTip'); $('btnExpand').title = I18N.t('overlay.expandTip');

  // overlay commands said in vibe mode ("缩小浮窗", "展开浮窗", "隐藏浮窗")
  function uiCommand(ev) {
    if (ev.ui === 'done') {  // "显示 10 条已完成" / "已完成全部显示" / "恢复默认" (the engine shows and reads the confirmation)
      if (vibe.limit.say(ev.show)) redrawBoard();
      noteInput();  // unfold, so the longer list is seen; it lasts until the overlay folds again
    }
    else if (ev.ui === 'mini') foldByHand();
    else if (ev.ui === 'expand') noteInput();
    else if (ev.ui === 'hide') window.airvibe.hide();
    else if (ev.ui === 'show') { window.airvibe.attention(); noteInput(); }
  }

  function vibeEvent(ev) {
    if (ev.type === 'vibe_ui') { uiCommand(ev); return; }
    $('vibe').hidden = false;
    if (ev.type === 'vibe_board') { renderBoard(ev); return; }
    if (ev.type === 'vibe_orca') {
      vibe.orcaAgents = ev.agents || []; vibe.orca = true; document.body.classList.add('orca');
      if (vibe.board) renderBoard(vibe.board); else renderOrcaBoard();
      return;
    }
    if (ev.type === 'vibe_shots') {  // F12 screenshots waiting for the next command (the pill shows them too)
      const n = ev.count || 0;
      $('vShots').hidden = !n; $('vShotsText').textContent = t.shots.replace('{n}', n);
      $('miniShots').hidden = !n; $('miniShots').textContent = t.shotsPill.replace('{n}', n);
      fit(); return;
    }
    if (ev.type === 'vibe_continuous') mini.always = Boolean(ev.on);
    // input: a command, the wake word, or push-to-talk (with the mic always on, "listening" is just waiting)
    // (a task the orchestrator hands to a worker in the background is not input)
    if ((ev.type === 'vibe_user' && ev.agent === vibe.current) || (ev.type === 'vibe_state' && (ev.state === 'awake'
        || (!mini.always && (ev.state === 'listening' || ev.state === 'transcribing'))))) noteInput();
    if (ev.agent != null && ev.type !== 'vibe_settings') {  // keep every session's view; show only the one looked at
      const v = viewOf(ev.agent);
      if (ev.type === 'vibe_state') { v.state = ev.state; if (ev.state === 'working') v.result = ''; }
      else if (ev.type === 'vibe_user') { v.user = userLine(ev); v.tools = []; v.text = ''; v.result = ''; }
      else if (ev.type === 'vibe_tool') { v.tools.push(ev.detail ? `${ev.name}: ${ev.detail}` : ev.name); v.tools.splice(0, v.tools.length - 20); }
      else if (ev.type === 'vibe_text') v.text = ev.text;
      else if (ev.type === 'vibe_done') { v.text = ev.result; v.result = ev.ok === false ? 'failed' : 'done'; }
      else if (ev.type === 'vibe_error') { v.text = '✗ ' + errText(ev); v.result = 'failed'; }
      if (ev.agent !== vibe.current) return;  // other sessions: board only
      vibe.tools = v.tools;
    }
    if (ev.type === 'vibe_state') { setVState(ev.state); miniState(ev.state); }
    else if (ev.type === 'vibe_user') { paintUser(userLine(ev)); $('vTools').textContent = ''; $('vText').textContent = ''; $('vFeed').scrollTop = 0; }
    else if (ev.type === 'vibe_tool') {
      $('vTools').textContent = '';
      vibe.tools.slice(-3).forEach((x) => $('vTools').append(el('span', null, x)));
    }
    else if (ev.type === 'vibe_text') { renderMd($('vText'), ev.text); $('vFeed').scrollTop = $('vFeed').scrollHeight; }
    else if (ev.type === 'vibe_done') { renderMd($('vText'), ev.result); miniState(ev.ok === false ? 'failed' : 'done'); }
    else if (ev.type === 'vibe_error') {
      // the error bar goes after 8 s; what the agent refused (a sign-in to do, a server to start) stays as the
      // session's reply until the next command
      showError(errText(ev));
      if (ev.agent != null) { renderMd($('vText'), '✗ ' + errText(ev)); miniState('failed'); }
    }
    else if (ev.type === 'vibe_ignored') { const u = $('vUser'); const keep = vibe.userLine;
      paintUser('(' + t.vibeIgnored + ') ' + ev.text); vibe.userLine = keep; u.classList.add('ignored');
      vibe.ignTimer = setTimeout(() => paintUser(keep || ''), 4000); }
    else if (ev.type === 'vibe_session') {
      // only a Claude Code session can be continued from Claude Code's history; another agent's is named
      const own = !ev.backend && ev.billing !== 'orca';
      $('vSession').textContent = `session ${ev.id.slice(0, 8)} · ${own ? t.sessionHint : (ev.backend || 'Orca')}`;
      $('vSession').title = $('vSession').textContent;  // the width cuts it
    }
    else if (ev.type === 'vibe_continuous') { $('vAlways').setAttribute('aria-pressed', String(ev.on)); $('vAlways').classList.toggle('on', ev.on); }
    else if (ev.type === 'vibe_settings') {
      $('vDir').textContent = `${ev.workdir} · ${ev.permission_mode}`;
      if (window.airvibe.vibeModeState) window.airvibe.vibeModeState(ev.permission_mode);  // the tray's radio follows
    }
    fit();
  }

  function renderBar() {
    $('dot').className = 'dot ' + (ui.engineUp ? 'up' : '');
    $('status').textContent = ui.engineUp ? t.idle : t.off;
  }

  let fitPending = false;
  function fit() {
    if (fitPending) return; fitPending = true;
    requestAnimationFrame(() => {
      fitPending = false;
      const r = fold.run ? fold.run.outer : $('panel').getBoundingClientRect();  // folding: both rectangles
      const h = $('ctHandle').getBoundingClientRect();  // no size unless clicks pass through the overlay
      window.airvibe.panelRect({ x: r.left, y: r.top, w: r.width, h: r.height,  // clicks elsewhere pass through
                               handle: h.width ? { x: h.left, y: h.top, w: h.width, h: h.height } : null });
      window.airvibe.resize(r.height + 2);
      if (mini.on) tipCut();
    });
  }
  // The pill's names end in an ellipsis when the width cuts them (CSS); those, and only those, show the
  // whole text on hover. Kept off text that fits: a tooltip popping up wherever the pointer passes is in the way.
  function tipCut() {
    for (const e of /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('#miniBoard .mtask, #miniTask'))) {
      const cut = e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1;
      if (cut) e.title = e.textContent; else e.removeAttribute('title');
    }
  }

  new ResizeObserver(() => fit()).observe($('panel'));

  // corner grip: width and the most height the overlay may take, remembered per mode by the main process
  function applySizeVar(s) { if (s && s.h) document.documentElement.style.setProperty('--maxh', s.h + 'px'); fit(); }
  window.airvibe.on('overlay-size', applySizeVar);
  if (window.airvibe.getSize) window.airvibe.getSize().then(applySizeVar).catch(() => {});
  // Only while the left button is held on the grip: a release the overlay never sees (let go over the app behind,
  // or the window went click-through under the pointer) ends the drag at the next move without the button, so a
  // hover never resizes. The main process keeps the mouse on the overlay from sizeStart to sizeDone.
  (() => {
    const grip = $('grip');
    let start = null; let pending = null;
    grip.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || start) return;
      e.preventDefault();
      try { grip.setPointerCapture(e.pointerId); } catch { /* not an active pointer */ }
      start = { id: e.pointerId, x: e.screenX, y: e.screenY, w: window.innerWidth, h: parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--maxh')) || window.innerHeight };
      if (window.airvibe.sizeStart) window.airvibe.sizeStart();
    });
    const end = () => {
      if (!start) return;
      const id = start.id; start = null; pending = null;
      try { if (grip.hasPointerCapture(id)) grip.releasePointerCapture(id); } catch { /* gone */ }
      window.airvibe.sizeDone();
    };
    grip.addEventListener('pointermove', (e) => {
      if (!start || e.pointerId !== start.id) return;
      if (!(e.buttons & 1)) { end(); return; }  // the button came up somewhere the overlay did not see
      pending = { w: start.w + (e.screenX - start.x), h: start.h + (e.screenY - start.y) };
      requestAnimationFrame(() => { if (pending) { window.airvibe.setSize(pending); pending = null; } });
    });
    for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) grip.addEventListener(type, end);
    window.addEventListener('pointermove', (e) => { if (start && !(e.buttons & 1)) end(); });  // outside the grip, uncaptured
    window.addEventListener('pointerup', end);
    window.addEventListener('blur', end);
  })();  // any size change: refit the window and the click area

  // The pill's corner grip: the unfolded overlay's grip, bottom right (thin edges were hard to find). The
  // pointer sets the width and the most height the pill takes while it is held (the main process keeps the mouse on
  // the overlay, as for the other grip); a dimension the pointer has not moved along (2 px) stays as it is, so a
  // sideways drag does not pin the height to what the pill shows. Let go, what changed is saved in the settings
  // ([overlay] mini_width / mini_height, also the settings window's and `airvibe config`'s) and the engine sends it back
  // as the look. A refused save goes back.
  (() => {
    const root = document.documentElement.style;
    const grip = $('miniGrip');
    let d = null;
    const anchor = () => ['left', 'right'].find((a) => document.body.classList.contains('fold-' + a)) || 'center';
    const end = () => {
      if (!d) return;
      const { id, size, moved, was } = d; d = null; miniDrag.on = false;
      try { if (grip.hasPointerCapture(id)) grip.releasePointerCapture(id); } catch { /* gone */ }
      if (window.airvibe.sizeDone) window.airvibe.sizeDone();
      if (!size || !(moved.w || moved.h)) return;
      const values = { ...(moved.w ? { 'overlay.mini_width': size.w } : {}), ...(moved.h ? { 'overlay.mini_height': size.h } : {}) };
      apiPost('/settings', { values }, 'PUT').catch((e) => {
        root.setProperty('--mini-w', was.w); root.setProperty('--mini-h', was.h);
        showError(String(e.message || e));
      });
    };
    grip.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || d || !mini.on || fold.run) return;
      e.preventDefault(); e.stopPropagation();
      try { grip.setPointerCapture(e.pointerId); } catch { /* not an active pointer */ }
      const r = $('panel').getBoundingClientRect();
      const css = getComputedStyle(document.documentElement);
      d = { id: e.pointerId, x: e.screenX, y: e.screenY, anchor: anchor(), start: { w: r.width, h: r.height }, size: null,
            moved: { w: false, h: false },
            was: { w: css.getPropertyValue('--mini-w').trim(), h: css.getPropertyValue('--mini-h').trim() } };
      miniDrag.on = true;
      if (window.airvibe.sizeStart) window.airvibe.sizeStart();
    });
    grip.addEventListener('pointermove', (e) => {
      if (!d || e.pointerId !== d.id) return;
      if (!(e.buttons & 1)) { end(); return; }  // the button came up somewhere the overlay did not see
      const dx = e.screenX - d.x; const dy = e.screenY - d.y;
      d.moved.w = d.moved.w || Math.abs(dx) > 2; d.moved.h = d.moved.h || Math.abs(dy) > 2;
      d.size = AirVibeFold.miniResize(d.start, dx, dy, d.anchor, window.innerWidth);
      if (d.moved.w) root.setProperty('--mini-w', d.size.w + 'px');
      if (d.moved.h) root.setProperty('--mini-h', d.size.h + 'px');
    });
    for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) grip.addEventListener(type, end);
    window.addEventListener('pointermove', (e) => { if (d && !(e.buttons & 1)) end(); });
    window.addEventListener('pointerup', end);
    window.addEventListener('blur', end);
  })();


  // ---- what waits on the user: the ❓ notice is the engine's waiting list (vibe_waiting), each entry
  // with its source, until it is answered (by voice, in Orca or in the session) or closed with ×; several: the
  // latest, with how many more (click: the list)
  const asks = window.AirVibeAsks.makeAsks({ chat: ak.srcChat, item: ak.srcItem, session: ak.srcSession });  // asks.js
  function renderAsks() {
    const box = $('asks'); const feed = $('vFeed');
    const atEnd = $('vText').textContent && feed.scrollTop + feed.clientHeight >= feed.scrollHeight - 2;
    if (asks.size < 2) box.classList.remove('list');
    const v = asks.view(box.classList.contains('list'));
    box.hidden = v.hidden;
    $('askText').textContent = v.text;
    $('askMore').hidden = !v.more;
    $('askMore').textContent = box.classList.contains('list') ? '−' : ak.more.replace('{n}', v.more);
    $('askMore').title = ak.moreTip.replace('{n}', v.more);
    box.title = v.all.join('\n');
    if (atEnd) feed.scrollTop = feed.scrollHeight;  // the strip takes room from the feed: the reply's end stays in sight
    fit();
  }
  $('askMore').addEventListener('click', () => { $('asks').classList.toggle('list'); renderAsks(); });
  $('askClose').title = ak.close;
  $('askClose').addEventListener('click', () => { asks.dismiss(); renderAsks(); });

  function showNotice(msg) {  // informational, same place as errors but calm
    const e = $('error'); e.classList.add('info'); e.textContent = msg; e.hidden = false; fit();
    setTimeout(() => { if (e.textContent === msg) { e.hidden = true; e.classList.remove('info'); fit(); } }, 6000);
  }
  // the first-start sentence on the speech engine in the overlay's current language, not the start-up one;
  // an info line like any notice (the engine's text is the fallback)
  function showEngineAdvice(fallback) {
    apiGet(`/settings/engine-advice?lang=${encodeURIComponent(I18N.lang)}`)
      .then((a) => showNotice(a.notice || fallback)).catch(() => showNotice(fallback));
  }
  function showError(msg, ms = 8000) {
    const e = $('error'); e.classList.remove('info'); e.textContent = msg; e.hidden = !msg; fit();
    if (msg) setTimeout(() => { if (e.textContent === msg) { e.hidden = true; fit(); } }, ms);
  }

  // ---- events ----
  function onEvent(ev) {
    switch (ev.type) {
      case 'preflight': {  // what would get in the way, found at startup
        const msgs = (ev.problems || []).map((p) => (t.pf[p.code] || p.code)
          .replace('{gb}', p.free_gb ?? '').replace('{err}', p.error || '').replace('{env}', p.env || ''));
        if (msgs.length) showError('⚠ ' + msgs.join(' · '), 60000);
        return;
      }
      case 'vibe_state': dictEvent(ev); vibeEvent(ev); return;
      case 'vibe_user': case 'vibe_tool': case 'vibe_text': case 'vibe_done': case 'vibe_error': case 'vibe_settings': case 'vibe_continuous': case 'vibe_session': case 'vibe_board': case 'vibe_ignored': case 'vibe_ui': case 'vibe_shots': case 'vibe_orca': vibeEvent(ev); return;
      case 'hotkeys': if (window.airvibe.hotkeys) window.airvibe.hotkeys(ev.keys); return;  // changed in the settings window: the app registers them
      case 'shot_taken': shotEvent(ev); return;  // a screenshot from the camera button or the screenshot key
      case 'vibe_overlay': setDoneMax(ev.done_max); return;  // overlay_done_max changed in the settings window
      case 'overlay_look': applyLook(ev); return;  // its look, saved in the settings window
      case 'vibe_talk': setTalk(ev); return;  // conversation mode: on/off, speaking, listening
      case 'vibe_talk_notice': if (ev.code === 'engine_advice') showEngineAdvice(ev.text); else showNotice(ev.text); return;  // e.g. no voice installed for a language
      case 'stt_loading': sttLoading(ev.on); return;  // the speech model is loading / ready
      case 'type_text': if (window.airvibe.typeText) window.airvibe.typeText(ev.text); return;  // macOS: the app pastes it
      case 'vibe_ask': {  // a worker needs the user: stays until answered or closed, unfolds the pill, shows a hidden overlay
        asks.event(ev); renderAsks(); window.airvibe.attention(); noteInput();
        return;
      }
      case 'vibe_ask_settled': if (asks.event(ev)) renderAsks(); return;  // answered by voice, in Orca or in the session
      case 'vibe_waiting': asks.event(ev); renderAsks(); return;  // the engine's whole list: the notice shows it
      case 'vibe_decisions': {  // "有什么要我决定的": the list stays up for two minutes, numbered to pick by voice
        const e = $('error'); e.classList.add('info');
        const lines = (ev.items || []).map((d) => `${d.i}. ${d.who}：${d.question}` + (d.options && d.options.length
          ? `（${d.options.map((o, k) => (k === d.recommended ? '★' : '') + o).join(' / ')}）` : ''));
        const text = lines.length ? '❓ ' + lines.join('\n') : ev.text;
        e.textContent = text; e.hidden = false; window.airvibe.attention(); noteInput(); fit();
        setTimeout(() => { if (e.textContent === text) { e.hidden = true; e.classList.remove('info'); fit(); } }, 120000);
        return;
      }
      case 'vibe_status': showNotice(ev.text); return;  // "现在都在干嘛"
      case 'vibe_answered': showNotice((ev.sent ? '✓ ' : '') + ev.text); return;  // what was sent to a chat or bot
      case 'vibe_restore': {  // unfinished tasks from before a restart: stays up for two minutes
        if (!ev.count) { showNotice(ev.text); return; }
        const e = $('error'); e.classList.add('info'); e.textContent = '↻ ' + ev.text; e.hidden = false; fit();
        setTimeout(() => { if (e.textContent === '↻ ' + ev.text) { e.hidden = true; e.classList.remove('info'); fit(); } }, 120000);
        return;
      }
      case 'vibe_budget': showNotice('⚠ ' + ev.text); return;
      case 'vibe_undo': showNotice('↶ ' + ev.text); return;
      case 'vibe_partial': dictEvent(ev); return;  // dictation: heard so far
      case 'vibe_dictated':  // typed into the focused window (or why not)
        dictEvent(ev);
        if (ev.cancelled) showNotice(dt.cancelled);
        else if (ev.reason === 'selection changed') showNotice(dt.selChanged + ev.text);
        else if (ev.reason === 'rewrite failed') showError(dt.failed);
        else showNotice((ev.ok === false ? '⚠ ' : '✎ ') + ev.text);
        return;
      case 'dictate_verbatim': setVerbatim(ev.on); return;  // switched here, in the console, the tray or the settings
      case 'vibe_announce': setAnnounce(ev.on); return;  // "播报": switched here, in the tray, the settings or by voice
      case 'vocab_proposed': showNotice((ev.learned ? dt.learned : dt.proposed).replace('{w}', ev.wrong).replace('{r}', ev.right)); return;
      default: return;
    }
        renderBar();
  }

  function connect(delay = 0) {
    setTimeout(() => {
      if (!cfg.token) return;
      ws = new WebSocket(`ws://127.0.0.1:${cfg.port}/ws?token=${encodeURIComponent(cfg.token)}`);
      ws.onopen = () => { ui.engineUp = true; renderBar(); loadVibeSettings(); loadVerbatim(); loadAnnounce(); loadDoneMax(); loadLook(); loadTalk(); };
      ws.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch (e) { console.error(e); } };
      ws.onclose = () => { ui.engineUp = false; renderBar(); connect(Math.min(5000, (delay || 500) * 2)); };
    }, delay);
  }

  $('btnHide').addEventListener('click', () => window.airvibe.hide());
  // "原样输入": one switch shared with the console, the tray and the settings window (kept by the engine)
  $('btnVerbatim').textContent = dt.verbatim; $('btnVerbatim').title = dt.verbatimTip;
  function setVerbatim(on) {
    $('btnVerbatim').setAttribute('aria-pressed', String(Boolean(on))); $('btnVerbatim').classList.toggle('on', Boolean(on));
    if (window.airvibe.verbatimState) window.airvibe.verbatimState(Boolean(on));  // the tray checkbox follows
    fit();
  }
  function redrawBoard() { if (vibe.board) renderBoard(vibe.board); else if (vibe.orcaAgents.length) renderOrcaBoard(); }
  function setDoneMax(n) {  // [vibe] overlay_done_max, changed in config.toml or the settings window
    if (vibe.limit.configure(n)) redrawBoard();
  }
  // the look: background opacity (only the panel's dark glass; below 60% the text gets a soft shadow), text
  // size, when Vibe folds. From the engine when it connects and on a saved change;
  // from the settings window through the app while a slider moves (a preview, not saved yet)
  function applyLook(l) {
    if (!l || typeof l !== 'object') return;
    const root = document.documentElement.style;
    if (Number.isFinite(l.opacity)) {
      root.setProperty('--glass-a', String(l.opacity / 100));
      document.body.classList.toggle('thin', l.opacity < 60);
    }
    if (Number.isFinite(l.text_scale)) root.setProperty('--text', String(l.text_scale / 100));
    if (Number.isFinite(l.fold_after_s) && l.fold_after_s * 1000 !== look.foldMs) {
      look.foldMs = l.fold_after_s * 1000;
      if (!mini.on) { clearTimeout(mini.timer); if (document.body.classList.contains('mode-vibe') && look.foldMs > 0) mini.timer = setTimeout(() => setMini(true), look.foldMs); }
    }
    if (!miniDrag.on) {  // the pill's size; while its grip is held the pointer sets it
      if (Number.isFinite(l.mini_width)) root.setProperty('--mini-w', l.mini_width + 'px');
      if (Number.isFinite(l.mini_height)) root.setProperty('--mini-h', l.mini_height + 'px');
    }
    fit();
  }
  window.airvibe.on('overlay-look', applyLook);
  async function loadLook() { try { applyLook(await apiGet('/overlay/look')); } catch { /* older engine */ } }
  async function loadDoneMax() { try { setDoneMax((await apiGet('/vibe/overlay')).done_max); } catch { /* older engine */ } }
  async function loadVerbatim() { try { setVerbatim((await apiGet('/vibe/verbatim')).on); } catch { /* older engine */ } }
  $('btnVerbatim').addEventListener('click', () => apiPost('/vibe/verbatim', { on: $('btnVerbatim').getAttribute('aria-pressed') !== 'true' })
    .catch((e) => showError(String(e.message || e))));
  // "播报": one switch for everything AirVibe says on its own; the engine keeps it (settings.json), off by default
  $('btnAnnounce').textContent = tk.announce;
  function setAnnounce(on) {
    on = Boolean(on);
    $('btnAnnounce').setAttribute('aria-pressed', String(on)); $('btnAnnounce').classList.toggle('on', on);
    $('btnAnnounce').title = tk.announceTip.replace('{state}', on ? 'ON' : 'OFF');
    if (window.airvibe.announceState) window.airvibe.announceState(on);  // the tray checkbox follows
    fit();
  }
  setAnnounce(false);
  async function loadAnnounce() { try { setAnnounce((await apiGet('/vibe/announce')).on); } catch { /* older engine */ } }
  $('btnAnnounce').addEventListener('click', () => apiPost('/vibe/announce', { on: $('btnAnnounce').getAttribute('aria-pressed') !== 'true' })
    .catch((e) => showError(String(e.message || e))));
  $('btnConsole').addEventListener('click', () => window.airvibe.openConsole());  // the full window; the overlay stays
  // the gear: the settings window, where every switch and value is (also the tray's "Settings…")
  $('btnSettings').title = I18N.t('overlay.settingsTip');
  $('btnConsole').title = I18N.t('overlay.consoleTip');
  $('grip').title = I18N.t('overlay.gripTip');
  $('miniGrip').title = I18N.t('overlay.gripTip');
  $('btnSettings').addEventListener('click', () => window.airvibe.openSettings());
  // the camera: a screenshot of what you are looking at (AirVibe's own windows are left out of it). Every
  // screenshot, from this button or the screenshot key, is answered here (shot_taken), also under the folded pill.
  const sk = I18N.dict('overlay.shot');
  $('btnShot').title = sk.tip;
  $('btnShot').addEventListener('click', () => window.airvibe.shot());
  let shotTimer = null;
  function shotEvent(ev) {
    const box = $('shotNote');
    const why = ev.error || '';
    const where = sk.vibe;
    const done = sk.ok;
    box.textContent = ev.ok ? done.replace('{n}', ev.n) + where : sk.fail + (why ? ': ' + why : '');
    box.classList.toggle('failed', !ev.ok); box.hidden = false;
    // a hidden overlay shows itself: a screenshot the user took is never left unanswered (one taken
    // automatically leaves a hidden overlay hidden)
    if (!ev.auto) window.airvibe.attention();
    clearTimeout(shotTimer); shotTimer = setTimeout(() => { box.hidden = true; fit(); }, ev.ok ? 4000 : 8000);
    fit();
  }
  // conversation mode: the 对话 button switches it; while a reply is read (or the answer listened for) a stop
  // button shows in the bar, also on the folded pill
  $('vTalk').textContent = tk.talk; $('vTalk').title = tk.talkTip; $('btnTalkStop').title = tk.stopTip;
  function setTalk(ev) {
    const on = Boolean(ev.on); const busy = ev.state === 'speaking' || ev.state === 'listening';
    $('vTalk').setAttribute('aria-pressed', String(on)); $('vTalk').classList.toggle('on', on);
    document.body.classList.toggle('talking', on);
    $('btnTalkStop').hidden = !busy;
    $('btnTalkStop').textContent = ev.state === 'speaking' ? tk.speaking : tk.listening;
    if (on && ev.state === 'speaking') noteInput();  // unfold: the whole reply is on screen while it is read
    fit();
  }
  async function loadTalk() { try { setTalk(await apiGet('/vibe/talk')); } catch { /* older engine */ } }
  $('vTalk').addEventListener('click', () => apiPost('/vibe/talk', { on: $('vTalk').getAttribute('aria-pressed') !== 'true' })
    .catch((e) => showError(String(e.message || e))));
  $('btnTalkStop').addEventListener('click', () => apiPost('/vibe/talk/stop', {}).catch(() => {}));
  $('vInput').placeholder = t.vPlaceholder; $('vMic').textContent = t.mic;
  $('vForm').addEventListener('submit', (e) => { e.preventDefault(); const v = $('vInput').value.trim(); if (v) { window.airvibe.vibeSend(v); $('vInput').value = ''; } });
  $('vMic').addEventListener('click', () => window.airvibe.vibeListen());
  $('vShotsClear').addEventListener('click', () => apiPost('/vibe/shots/clear', {}).catch(() => {}));
  $('vAlways').textContent = t.always;
  $('vAlways').addEventListener('click', () => window.airvibe.vibeAlways($('vAlways').getAttribute('aria-pressed') !== 'true'));
  function showVibe() {  // this build has one mode
    document.body.classList.add('mode-vibe');
    $('vibe').hidden = false; $('vInput').focus(); loadVibeSettings();
    if (mini.pinned) { clearTimeout(mini.timer); setMini(true, true); } else noteInput();  // folded by hand: stays folded
    fit();
  }
  window.airvibe.on('vibe-toggle', (on) => { if (on) showVibe(); });
  showVibe();
  window.airvibe.on('notice', (text) => showNotice(String(text || '')));  // from the app (macOS: pasted text waits on the clipboard)
  let engineError = '';
  window.airvibe.on('engine', (e) => {
    if (e.token) { cfg = { port: e.port, token: e.token }; if (!ws) connect(); }
    ui.engineUp = Boolean(e.up); renderBar();
    // why the engine stopped (its last error line, e.g. the line of config.toml to fix): stays while it is down
    if (!e.up && e.error) { engineError = `${t.off}: ${e.error}`; showError(engineError, 10 * 60 * 1000); }
    if (e.up && engineError) { if ($('error').textContent === engineError) showError(''); engineError = ''; }
  });
  window.airvibe.on('error', (m) => showError(m));
  // Click-through: the app lets every click on the overlay through to the window behind it, while a
  // full-screen game is in front or when it is switched on by hand. The dot at the left end of the bar is the only
  // part that still takes a click: it gives the overlay back (during a game, until the pointer has left it a while).
  const ctText = I18N.dict('overlay.clickThrough');
  $('ctTag').textContent = ctText.tag;
  function setThrough(s) {
    if (!s) return;
    document.body.classList.toggle('through', Boolean(s.clickThrough));
    $('ctHandle').title = ctText[s.clickThroughWhy] || ctText.manual;  // game, app (a program on the list), manual
    fit();  // the app needs the dot's place
  }
  $('ctHandle').addEventListener('click', () => window.airvibe.clickThroughHandle());
  // opened by the dot during a game the overlay does not take the focus (the game keeps the keyboard); a click
  // into a text field asks for it
  $('panel').addEventListener('pointerdown', (e) => { if (e.target.closest && e.target.closest('input, textarea')) window.airvibe.wantFocus(); });
  window.airvibe.on('state', (s) => { setThrough(s); renderBar(); });
  window.airvibe.config().then((c) => setThrough(c && c.state)).catch(() => {});  // an overlay opened while it is on

  async function apiGet(route) {
    const r = await fetch(`http://127.0.0.1:${cfg.port}${route}`, { headers: { 'x-airvibe-token': cfg.token } });
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  }
  async function apiPost(route, body, method = 'POST') {
    const r = await fetch(`http://127.0.0.1:${cfg.port}${route}`, { method,
      headers: { 'x-airvibe-token': cfg.token, 'content-type': 'application/json' }, body: JSON.stringify(body || {}) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || String(r.status));
    return r.json();
  }

  async function loadVibeSettings() {
    try {
      const r = await fetch(`http://127.0.0.1:${cfg.port}/vibe/settings`, { headers: { 'x-airvibe-token': cfg.token } });
      if (r.ok) { const v = await r.json(); $('vDir').textContent = `${v.workdir || '.'} · ${v.permission_mode}`; }
    } catch { /* engine not up yet */ }
  }
  window.airvibe.config().then((c) => { cfg = { port: c.port, token: c.token }; if (c.token) { connect(); loadVibeSettings(); } });
  renderBar();
})();
