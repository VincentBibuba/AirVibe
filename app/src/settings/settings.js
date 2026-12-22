'use strict';
// Settings window: every switch and value of AirVibe in one place. The rows come from the engine's settings schema
// (GET /settings; a change is saved at once with PUT /settings, into <data>/settings.json) plus the switches of
// the running app that the tray also has (mode, microphone always on, click-through...), and the hotkeys.
// Opened by the overlay's gear button and the tray's "Settings…".

(() => {
  // an element of this window's page by id: any, its kind is whatever the HTML has (tools/check_dom_ids.py checks the ids)
  /** @type {(id: string) => any} */
  const $ = (id) => document.getElementById(id);
  /** @type {<K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string | null, text?: string | null) => HTMLElementTagNameMap[K]} */
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  // the window's sections, in this order
  const GROUPS = ['general', 'vibe', 'dictate', 'voice', 'notify', 'models', 'advanced', 'hotkeys'];

  // every word of this window is in the string tables (app/src/i18n: settings.ui.*, settings.group.*,
  // settings.key.<key> and .hint, settings.choice.<key>:<value>, settings.hotkey.*)

  // The app's own switches: rows of the engine's schema with ``app`` (and 穿透模式), read from the app's state and
  // switched through the app; the engine stores none of them. No row is made here: every row comes from the schema.
  /** @type {Record<string, AirVibeLiveSwitch>} */
  const LIVE = {
    'app.privacy': { get: (c) => c.state.privacy, set: (v) => window.airvibe.setPrivacy(v) },
    // 穿透模式: the app keeps it in settings.json; switched here through the app, like the tray, the overlay's
    // dot and Ctrl+Alt+M, and it follows them at once (the app sends its state)
    'overlay.click_through': { get: (c) => c.state.clickThrough, set: (v) => window.airvibe.clickThrough(v) },
    'app.autostart': { get: (c) => c.startWithWindows, set: (v) => window.airvibe.setStartWithWindows(v) },
    'app.always': { get: (c) => c.state.vibeAlways, set: (v) => window.airvibe.vibeAlways(v) },
    'app.talk': { get: (c) => c.talk, set: (v) => api('POST', '/vibe/talk', { on: v }) },
    // quiet hours' "sound on for now": the engine's until the window ends; the tray follows
    'app.quiet_override': { get: (c) => c.quietOverride,
      set: (v) => api('POST', '/quiet/override', { on: v }).then(() => window.airvibe.settingsChanged && window.airvibe.settingsChanged([])) },
  };
  const LANG_NAMES = { zh: '中文', ja: '日本語', en: 'English' };  // language choices, the same in every language

  /** @type {AirVibeConfig | null} */
  let cfg = null;  // the app's side: port, token, state, hotkeys, dataDir, and `talk` (conversation mode now)
  // the words (app/src/i18n): in the language the app handed over until the settings say which (load)
  const boot = window.airvibeI18n.forWindow();
  let I = boot.t;
  const rows = new Map();  // key -> { item, input, row, value }

  async function api(method, route, body) {
    const r = await fetch(`http://127.0.0.1:${cfg.port}${route}`, {
      method, headers: { 'x-airvibe-token': cfg.token, 'content-type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || String(r.status));
    return r.json();
  }

  function words(key) {  // [name, hint]
    if (I.has(`settings.key.${key}`)) return [I(`settings.key.${key}`), I.has(`settings.key.${key}.hint`) ? I(`settings.key.${key}.hint`) : ''];
    return [key, ''];
  }
  function choiceLabel(item, c) {
    const k = `settings.choice.${item.key}:${c}`;
    return (I.has(k) ? I(k) : '') || (item.names || {})[c] || LANG_NAMES[c] || c;
  }
  const mac = window.airvibe.i18n?.platform === 'darwin';  // shortcuts and system names as a Mac has them
  const accel = (a) => (mac ? window.airvibeI18n.macKeys : String)(a.replace('CommandOrControl', 'Ctrl')).replace(/\+/g, ' + ');

  // the row's control: a select, an input, or the languages' or programs' editor (a div with setList/list)
  /** @param {AirVibeSettingItem} item @returns {any} */
  function control(item) {
    let input;
    if (item.type === 'choice') {
      input = el('select');
      for (const c of item.choices) { const o = el('option', null, choiceLabel(item, c)); o.value = String(c); input.append(o); }
    } else if (item.type === 'bool') {
      input = el('input'); input.type = 'checkbox';
    } else if (item.type === 'langs') {  // the languages: one tick each, in their own names
      input = el('div', 'langs');
      for (const c of item.choices) {
        const lab = el('label', 'lang'); const box = el('input'); box.type = 'checkbox'; box.value = String(c);
        lab.append(box, el('span', null, choiceLabel(item, c)), el('span', 'lnote'));
        input.append(lab);
      }
    } else if (item.type === 'apps') {  // program names: chips, a box to add one, a picker of running programs
      input = appsEditor();
    } else if (item.type === 'agents') {  // ACP agents: one "name = command" per line
      input = el('textarea', 'agents'); input.rows = 3; input.spellcheck = false;
      input.placeholder = I('settings.ui.agentsHint');
    } else if (slider(item)) {  // from min to max (the overlay's look), or a volume in percent
      input = el('input'); input.type = 'range';
      input.min = String(item.min || 0); input.max = String(item.max || 100); input.step = String(item.step || (item.type === 'level' ? 5 : 1));
    } else if (item.type === 'time') {  // HH:MM (quiet hours)
      input = el('input'); input.type = 'time';
    } else if (item.type === 'number' || item.type === 'int') {
      input = el('input'); input.type = 'number'; input.step = item.type === 'int' ? '1' : 'any';
      if (item.type === 'int') input.min = '0';
    } else {
      input = el('input'); input.type = 'text'; input.spellcheck = false;
      if (item.type === 'list') input.placeholder = I('settings.ui.listHint');
      if (item.type === 'auto_int') input.placeholder = 'auto';
    }
    return input;
  }
  const slider = (item) => item.type === 'range' || item.type === 'level';
  const scale = (item) => (item.type === 'level' ? 100 : 1);  // a volume is stored as 0-1 and shown as 0-100%
  const unit = (item) => (item.type === 'level' ? '%' : item.unit || '');
  function show(rec, v) {  // put a value into the row's control
    const { item, input } = rec;
    if (slider(item)) {  // the value itself is kept: one off the slider's steps (88%) is not moved to 90
      rec.value = v == null ? null : Number(v);
      const shown = rec.value == null ? null : Math.round(rec.value * scale(item));
      input.value = String(shown ?? (item.min || 0));
      if (window.airvibeSyncRange) window.airvibeSyncRange(input);
      rec.out.textContent = shown == null ? '' : `${shown}${unit(item)}`;
      return;
    }
    if (item.type === 'bool') input.checked = Boolean(v);
    else if (item.type === 'apps') input.setList(v || []);
    else if (item.type === 'agents') input.value = Object.entries(v || {}).map(([k, c]) => `${k} = ${c}`).join('\n');
    else if (item.type === 'langs') for (const b of input.querySelectorAll('input')) b.checked = (v || []).includes(b.value);
    else if (item.type === 'choice') {
      v = v == null ? '' : String(v);
      if (![...input.options].some((o) => o.value === v)) { const o = el('option', null, v); o.value = v; input.append(o); }  // set in config.toml
      input.value = v;
    }
    else input.value = Array.isArray(v) ? v.join(', ') : (v ?? '');
    rec.value = read(rec);
  }
  const numeric = (item) => item.type === 'choice' && item.choices.every((c) => typeof c === 'number');
  function read({ item, input }) {
    if (item.type === 'bool') return input.checked;
    if (item.type === 'langs') return [...input.querySelectorAll('input:checked')].map((b) => b.value);
    if (item.type === 'apps') return input.list();
    if (item.type === 'agents') {  // "name = command" lines; the engine checks the names
      const lines = input.value.split('\n').map((l) => l.trim()).filter(Boolean);
      return Object.fromEntries(lines.map((l) => [l.slice(0, Math.max(0, l.indexOf('='))).trim() || l, l.includes('=') ? l.slice(l.indexOf('=') + 1).trim() : '']));
    }
    if (slider(item) || numeric(item)) return input.value === '' ? null : Number(input.value) / scale(item);
    if (item.type === 'number' || item.type === 'int') return input.value === '' ? null : Number(input.value);
    if (item.type === 'list') return input.value.split(/[,，]/).map((x) => x.trim()).filter(Boolean);
    return input.value.trim();
  }

  function message(text, cls) { const m = $('msg'); m.textContent = text; m.className = cls || 'muted'; }
  function mark(rec, cls) {
    rec.row.classList.remove('saved', 'failed'); rec.row.classList.add(cls);
    clearTimeout(rec.timer); rec.timer = setTimeout(() => rec.row.classList.remove(cls), 2500);
  }

  // a control changed: save it (or switch it) at once; on a failure the control goes back
  async function commit(rec) {
    const now = read(rec);
    if (now === null || JSON.stringify(now) === JSON.stringify(rec.value)) return;
    const before = rec.value;
    try {
      if (rec.item.set) {
        await rec.item.set(now);
        await refreshLive();
        message(`${words(rec.item.key)[0]}: ${I('settings.ui.switched')}`, 'ok');
      } else {
        const r = await api('PUT', '/settings', { values: { [rec.item.key]: now } });
        if (window.airvibe.settingsChanged) window.airvibe.settingsChanged([rec.item.key]);  // the tray's language, the rule
        if (rec.item.key === 'ui_lang') { await load(); return; }  // the window's own language
        show(rec, r.values[rec.item.key]);
        if (rec.item.key === 'languages') { for (const [k, x] of rows) if (x.item.follows) { follow(x); if (k in r.values) show(x, r.values[k]); } }
        if (rec.item.key === 'languages' || rec.item.key === 'stt.engine') langNotes();
        if (rec.item.key === 'languages' || rec.item.key === 'stt.engine') await engineAdvice(rec.item.key === 'languages');
        if (rec.item.type === 'accel') {  // one of the app's own keys: it registers the key now and says if it cannot
          const dead = await window.airvibe.hotkeys({ [rec.item.key.split('.')[1]]: rec.value });
          taken(rec, Boolean(rec.value) && (dead || []).includes(rec.value));
          if (rec.row.querySelector('.taken')) { mark(rec, 'failed'); message(`${words(rec.item.key)[0]}: ${I('settings.ui.savedTaken')}`, 'err'); return; }
        }
        const how = r.restart && r.restart.length ? I('settings.ui.savedRestart') + r.restart.map((k) => words(k)[0]).join('、')
          : rec.item.restart ? I('settings.ui.saved') : I('settings.ui.savedNow');
        message(`${words(rec.item.key)[0]}: ${how}`, 'ok');
        if (rec.item.group === 'voice') for (const n of document.querySelectorAll('.trynote')) n.textContent = '';  // why a 试听 was silent
      }
      mark(rec, 'saved');
    } catch (e) {
      show(rec, before); mark(rec, 'failed');
      if (rec.item.preview) preview(rec, before);  // the overlay goes back too
      message(`${words(rec.item.key)[0]}: ${I('settings.ui.failed')}${e.message || e}`, 'err');
    }
  }

  // 试听: the engine plays this kind of sound after what it is reading, at the volumes as they are now (a
  // change made just before is saved first); next to the button: playing, waiting, or why nothing is heard
  let saving = Promise.resolve();
  function withTry(kind) {
    const btn = el('button', 'small', I('settings.ui.tryIt')); btn.type = 'button';
    const note = el('div', 'trynote'); note.setAttribute('role', 'status');
    btn.addEventListener('click', async () => {
      note.textContent = '';
      await saving;
      try {
        const r = await api('POST', '/vibe/sound/test', { kind });
        note.textContent = I(r.silent ? `settings.ui.silent.${r.silent}` : r.waits ? 'settings.ui.tryWaits' : 'settings.ui.tried');
        note.classList.toggle('warn', Boolean(r.silent));
      } catch (e) { note.textContent = I('settings.ui.tryFail') + (e.message || e); note.classList.add('warn'); }
    });
    return [btn, note];
  }

  // the languages: a row with ``follows`` offers only the ticked ones (and the value it has, and "" / auto)
  function follow(rec) {
    const { item, input } = rec;
    const keep = (rows.get(item.follows) || {}).value;
    if (!Array.isArray(keep)) return;
    const now = input.value;
    input.textContent = '';
    for (const c of item.choices) {
      if (c !== '' && c !== 'auto' && c !== now && !keep.includes(c)) continue;
      const o = el('option', null, choiceLabel(item, c)); o.value = c; input.append(o);
    }
    input.value = now;
  }
  // next to each language: when the chosen speech engine does not recognise it, or only Whisper does
  function langNotes() {
    const rec = rows.get('languages');
    if (!rec) return;
    const support = rec.item.support || {};
    const engine = (rows.get('stt.engine') || {}).value;
    for (const lab of rec.input.querySelectorAll('label')) {
      const c = lab.querySelector('input').value;
      const by = Object.keys(support).filter((e) => support[e].includes(c));
      lab.querySelector('.lnote').textContent = engine && support[engine] && !support[engine].includes(c) ? I('settings.ui.notOnEngine')
        : by.length === 1 && by[0] === 'whisper' ? I('settings.ui.whisperOnly') : '';
    }
  }

  // the speech engine for this computer (GET /settings/engine-advice): the recommended one is marked in the
  // list, the reason is one line under it, and a pick that is not the recommended one (or too heavy for this
  // computer) gets its warning line; the choice itself is never blocked. The engine words both lines in the UI
  // language; a failed request leaves the list as it is.
  /** @type {AirVibeEngineAdvice | null} */
  let advice = null;
  async function engineAdvice(fetchIt) {
    const rec = rows.get('stt.engine');
    if (!rec) return;
    if (fetchIt) { try { advice = await api('GET', '/settings/engine-advice'); } catch { advice = null; } }
    for (const o of rec.input.options) {
      o.textContent = choiceLabel(rec.item, o.value) + (advice && o.value === advice.recommended ? ` · ${I('settings.ui.recommended')}` : '');
    }
    let box = rec.row.querySelector('.advice');
    if (!advice) { if (box) box.remove(); return; }
    if (!box) { box = el('div', 'advice'); box.append(el('div', 'why'), el('div', 'engwarn')); rec.row.querySelector('.text').append(box); }
    box.querySelector('.why').textContent = advice.reason.text;
    const mine = advice.engines.find((e) => e.engine === rec.value);
    const warn = box.querySelector('.engwarn');
    warn.textContent = mine && mine.status !== 'recommended' && mine.warn ? mine.warn.text : '';
    warn.dataset.status = mine ? mine.status : '';
  }

  // a look slider moving: the overlay shows it at once through the app; it is saved when let go ('change')
  function preview(rec, v) {
    if (window.airvibe.overlayLook) window.airvibe.overlayLook({ [rec.item.key.split('.')[1]]: v });
  }

  // The programs that switch click-through on: each a chip with ×, a box to type one more, and a list of the
  // programs that have a window now (the engine reads them; one click adds one). A change fires 'change' on the
  // editor, which saves the list like any row.
  function appsEditor() {
    const box = /** @type {HTMLDivElement & { setList(v: unknown): void, list(): string[] }} */ (el('div', 'apps'));
    const chips = el('div', 'chips');
    const bar = el('div', 'apps-bar');
    const text = el('input'); text.type = 'text'; text.spellcheck = false; text.placeholder = I('settings.apps.placeholder');
    const add = el('button', 'small', I('settings.apps.add')); add.type = 'button';
    const pick = el('button', 'small ghost', I('settings.apps.pick')); pick.type = 'button';
    const picker = el('div', 'picker'); picker.hidden = true;
    bar.append(text, add, pick);
    box.append(chips, bar, picker);
    let list = [];
    const norm = (x) => String(x || '').trim().replace(/^.*[\\/]/, '').replace(/\.exe$/i, '').toLowerCase();
    const changed = () => box.dispatchEvent(new Event('change'));
    function draw() {
      chips.textContent = '';
      if (!list.length) chips.append(el('span', 'muted', I('settings.apps.empty')));
      for (const n of list) {
        const chip = el('span', 'chip', n);
        const x = el('button', 'x', '×'); x.type = 'button'; x.title = I('settings.apps.remove', { name: n });
        x.setAttribute('aria-label', x.title);
        x.addEventListener('click', () => { list = list.filter((m) => m !== n); draw(); changed(); });
        chip.append(x); chips.append(chip);
      }
      for (const b of /** @type {NodeListOf<HTMLButtonElement>} */ (picker.querySelectorAll('button[data-exe]'))) b.disabled = list.includes(b.dataset.exe);
    }
    function take(name) {
      const n = norm(name);
      if (n && !list.includes(n)) { list = [...list, n]; draw(); changed(); }
    }
    text.addEventListener('change', (e) => e.stopPropagation());  // typing is not a change of the list
    text.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); take(text.value); text.value = ''; } });
    add.addEventListener('click', () => { take(text.value); text.value = ''; text.focus(); });
    pick.addEventListener('click', async () => {
      if (!picker.hidden) { picker.hidden = true; return; }
      picker.hidden = false; picker.textContent = '…';
      try {
        const { windows } = await api('GET', '/foreground/windows');
        picker.textContent = '';
        const head = el('div', 'picker-head'); head.append(el('span', 'muted', I('settings.apps.pickTitle')));
        const close = el('button', 'small ghost', I('settings.apps.close')); close.type = 'button';
        close.addEventListener('click', () => { picker.hidden = true; });
        head.append(close); picker.append(head);
        if (!windows.length) picker.append(el('div', 'muted', I('settings.apps.pickNone')));
        for (const w of windows) {
          const b = el('button', 'pick'); b.type = 'button'; b.dataset.exe = w.exe; b.title = w.title;
          b.append(el('span', 'exe', w.exe), el('span', 'title', w.title));
          b.addEventListener('click', () => take(w.exe));
          picker.append(b);
        }
        draw();
      } catch (e) {
        picker.textContent = I('settings.apps.pickFail') + (e.message || e);
      }
    });
    box.setList = (v) => { list = (Array.isArray(v) ? v : []).map(norm).filter(Boolean); draw(); };
    box.list = () => [...list];
    return box;
  }

  /** @param {HTMLElement} box @param {AirVibeSettingItem & Partial<AirVibeLiveSwitch>} item @param {unknown} value */
  function addRow(box, item, value) {
    const [name, hint] = words(item.key);
    const row = el('div', 'row'); row.dataset.key = item.key;
    const id = 'f_' + item.key.replace(/\W/g, '_');
    const text = el('div', 'text');
    const lab = el('label', 'name', name); lab.htmlFor = id;
    if (item.restart) lab.append(el('span', 'badge', I('settings.ui.restart')));
    text.append(lab);
    if (hint) text.append(el('div', 'hint', hint));
    const input = control(item); input.id = id;
    const ctl = el('div', 'ctl'); ctl.append(input);
    const out = slider(item) ? el('output', 'rval') : null;
    if (out) { out.htmlFor = id; ctl.append(out); }
    if (item.sound) ctl.append(...withTry(item.sound));
    row.append(text, ctl);
    row.dataset.find = [name, hint, item.key, ...(item.choices || []).map((c) => choiceLabel(item, c))].join(' ').toLowerCase();
    box.append(row);
    const rec = { item, input, row, value: null, out };
    show(rec, value);
    if (item.follows) follow(rec);
    if (item.type === 'langs' || item.type === 'apps' || item.type === 'agents') row.classList.add('wide');
    if (out) input.addEventListener('input', () => {
      out.textContent = `${input.value}${unit(item)}`;
      if (item.preview) preview(rec, Number(input.value));
    });
    if (item.type === 'accel') taken(rec, Boolean(rec.value) && (cfg.keysTaken || []).includes(rec.value));
    input.addEventListener('change', () => { saving = Promise.all([saving, commit(rec)]).then(() => {}); });
    rows.set(item.key, rec);
  }

  // the fixed keys, read-only, under the ones that are settings
  function hotkeyRows(box) {
    box.append(el('div', 'note', I('settings.hotkey.how')));
    for (const h of cfg.hotkeys || []) {
      const what = I.has(`settings.hotkey.${h.id}`) ? I(`settings.hotkey.${h.id}`) : h.id;
      const row = el('div', 'row');
      const text = el('div', 'text'); text.append(el('div', 'name', what));
      const ctl = el('div', 'ctl');
      if (h.taken) ctl.append(el('span', 'badge taken', I('settings.ui.taken')));
      ctl.append(el('kbd', null, accel(h.accel)));
      row.append(text, ctl);
      row.dataset.find = `${what} ${accel(h.accel)}`.toLowerCase();
      box.append(row);
    }
  }
  // one of the app's own keys that could not be registered (another app holds it): marked on its row
  function taken(rec, on) {
    const old = rec.row.querySelector('.taken'); if (old) old.remove();
    if (on) rec.row.querySelector('.name').append(el('span', 'badge taken', I('settings.ui.taken')));
  }

  /** @param {AirVibeSettingItem[]} schema @param {Record<string, unknown>} values */
  function render(schema, values) {
    const form = $('form'); form.textContent = ''; rows.clear();
    const nav = $('nav'); nav.textContent = '';
    /** @type {(AirVibeSettingItem & Partial<AirVibeLiveSwitch>)[]} */
    const items = schema.map((i) => (LIVE[i.key] ? { ...i, ...LIVE[i.key] } : i));  // the app's switches: get / set
    for (const g of GROUPS) {
      const mine = items.filter((i) => i.group === g);
      if (!mine.length && g !== 'hotkeys') continue;
      const [title, about] = I.has(`settings.group.${g}`) ? [I(`settings.group.${g}`), I(`settings.group.${g}.about`)] : [g, ''];
      const box = el('section', 'group'); box.id = 'g_' + g;
      box.append(el('h2', null, title), el('div', 'about', about));
      const subs = {};  // a block of the section with its own title (``sub`` in the schema: 穿透)
      for (const item of mine) {
        let into = box;
        if (item.sub) {
          if (!subs[item.sub]) {
            subs[item.sub] = el('div', 'sub'); subs[item.sub].id = 's_' + item.sub;
            subs[item.sub].append(el('h3', null, I(`settings.sub.${item.sub}`)), el('div', 'about', I(`settings.sub.${item.sub}.about`)));
            box.append(subs[item.sub]);
          }
          into = subs[item.sub];
        }
        addRow(into, item, item.get ? item.get(cfg) : values[item.key]);
      }
      if (g === 'hotkeys') hotkeyRows(box);
      if (g === 'advanced') {
        const note = el('div', 'note'); note.append(el('span', null, I('settings.configOnly')));
        const open = el('button', 'small', I('settings.ui.openConfig')); open.type = 'button';
        open.addEventListener('click', async () => {
          const err = await window.airvibe.openPath(`${cfg.dataDir}/config.toml`);
          if (err) message(String(err), 'err');
        });
        note.append(open); box.append(note);
      }
      form.append(box);
      const go = el('button', null, title); go.type = 'button';
      go.addEventListener('click', () => {
        $('search').value = ''; filter();
        box.style.scrollMarginTop = `${document.querySelector('header').offsetHeight + 8}px`;  // taller in a narrow window
        box.scrollIntoView({ block: 'start' });
      });
      nav.append(go);
    }
    langNotes();
    filter();
    engineAdvice(true);
  }

  // the search box: rows whose name, hint, key or choices have every word; a section without one is hidden
  function filter() {
    const need = $('search').value.toLowerCase().split(/\s+/).filter(Boolean);
    let any = false;
    for (const box of /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('.group'))) {
      let n = 0;
      const title = box.querySelector('h2').textContent.toLowerCase();
      for (const row of /** @type {NodeListOf<HTMLElement>} */ (box.querySelectorAll('.row'))) {
        const hit = need.every((w) => row.dataset.find.includes(w) || title.includes(w));
        row.hidden = !hit; if (hit) n++;
      }
      for (const note of /** @type {NodeListOf<HTMLElement>} */ (box.querySelectorAll('.note'))) note.hidden = need.length > 0;
      for (const sub of /** @type {NodeListOf<HTMLElement>} */ (box.querySelectorAll('.sub'))) sub.hidden = ![.../** @type {NodeListOf<HTMLElement>} */ (sub.querySelectorAll('.row'))].some((row) => !row.hidden);
      box.hidden = !n; any = any || n > 0;
    }
    $('empty').hidden = any;
  }

  // the app's side: its state, and whether conversation mode is on now
  async function appSide() {
    const c = await window.airvibe.config();
    try { c.talk = Boolean((await fetch(`http://127.0.0.1:${c.port}/vibe/talk`, { headers: { 'x-airvibe-token': c.token } }).then((r) => r.json())).on); } catch { c.talk = false; }
    try { c.quietOverride = Boolean((await fetch(`http://127.0.0.1:${c.port}/quiet`, { headers: { 'x-airvibe-token': c.token } }).then((r) => r.json())).override); } catch { c.quietOverride = false; }
    return c;
  }
  async function refreshLive() {
    cfg = await appSide();
    for (const [key, live] of Object.entries(LIVE)) { const rec = rows.get(key); if (rec && rec.input !== document.activeElement) show(rec, live.get(cfg)); }
  }
  // coming back to the window: what the tray, the overlay or a voice command switched meanwhile
  async function refresh() {
    try {
      await refreshLive();
      const s = await api('GET', '/settings');
      for (const [key, rec] of rows) if (!rec.item.set && rec.input !== document.activeElement && key in s.values) show(rec, s.values[key]);
    } catch { /* the engine is restarting */ }
  }

  /** the engine's settings (GET /settings) and the app's side, into the rows */
  async function load() {
    cfg = await appSide();
    try {
      const s = await api('GET', '/settings');
      // the UI language: 「界面和提示的语言」 when set, else the system's; the tray and the other windows use the same
      const tables = (window.airvibe.i18n && window.airvibe.i18n.tables) || (await window.airvibe.strings()) || {};
      const ui = window.airvibeI18n.uiLang(s.values, { explicit: s.explicit, system: boot.system });
      I = window.airvibeI18n.makeT(tables, ui, { mac });
      document.title = I('settings.ui.title'); $('title').textContent = I('settings.ui.title'); $('where').textContent = I('settings.ui.where');
      $('search').placeholder = I('settings.ui.search'); $('empty').textContent = I('settings.ui.none');
      render(s.schema, s.values);
      message('');
    } catch (e) {
      message(I('settings.ui.loadFail') + (e.message || e), 'err');
    }
  }

  $('search').addEventListener('input', filter);
  window.addEventListener('focus', refresh);
  // the app's state changed (the tray, the overlay's dot, Ctrl+Alt+M, a listed program in front): the
  // live switches follow at once, 穿透模式 among them
  window.airvibe.on('state', (st) => {
    if (!cfg || !st) return;
    cfg.state = { ...cfg.state, ...st };
    for (const [key, live] of Object.entries(LIVE)) { const rec = rows.get(key); if (rec) show(rec, live.get(cfg)); }
  });
  load();
})();
