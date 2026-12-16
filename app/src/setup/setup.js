// The first-launch setup window: languages, speech engine, keys, agent, microphone, (macOS)
// permissions, ready. The download starts when the engine is chosen and goes on in the background while the later
// pages are answered; the last page waits for it, applies the keys and the agent, and shows the self-test.
'use strict';
(() => {
  const api = window.airvibeInstall;
  const I = window.airvibeI18n;
  const boot = api.i18n;
  const mac = boot.platform === 'darwin';
  const PAGES = mac ? ['welcome', 'languages', 'engine', 'keys', 'agent', 'mic', 'access', 'done']
    : ['welcome', 'languages', 'engine', 'keys', 'agent', 'mic', 'done'];
  // the speech languages offered first; the rest under "More" (native names; airvibe.languages has the same codes)
  const COMMON = [['zh', '中文（简体）'], ['zh-Hant', '中文（繁體）'], ['en', 'English'], ['ja', '日本語']];
  const MORE = [['ko', '한국어'], ['es', 'Español'], ['fr', 'Français'], ['de', 'Deutsch'], ['pt', 'Português'], ['ru', 'Русский'],
    ['it', 'Italiano'], ['tr', 'Türkçe'], ['ar', 'العربية'], ['hi', 'हिन्दी'], ['id', 'Bahasa Indonesia'], ['vi', 'Tiếng Việt'], ['th', 'ไทย']];
  const UI = [['zh', '简体'], ['zh-Hant', '繁體'], ['ja', '日本語'], ['en', 'English']];
  // a speech engine row -> its words in the tables
  const ENGINE_TEXT = (row) => {
    if (row.engine === 'qwen3_asr_gpu') return /0\.6B/.test(row.model) ? 'qwen-small' : 'qwen-big';
    if (row.engine === 'whisper') return row.model === 'small' ? 'whisper-cpu' : 'whisper-gpu';
    return { funasr_nano_gpu: 'funasr-gpu', funasr_nano: 'funasr-cpu', sense_voice: 'sense' }[row.engine] || 'sense';
  };

  const sysLang = I.fromLocale(boot.system) || 'en';
  const S = {
    page: 'welcome', lang: sysLang, t: I.makeT(boot.tables, sysLang, { mac }),
    languages: sysLang === 'en' ? ['en'] : [sysLang, 'en'], more: false,
    plan: null, planKey: '', planError: '', planErrorKind: '', planning: null,
    engine: '', china: false, chinaTouched: false, chinaAuto: false,
    keys: '', agent: '', workdir: '', defaultWorkdir: '', progress: { status: 'idle', steps: {}, bytes: 0, total: 0 }, started: null,
    finish: null, finishing: false, autostart: false,
    mic: { stream: null, level: 0, heard: false, denied: false, devices: [], device: '', timer: 0, fake: false },
    trusted: false, trustTimer: 0,
  };
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const t = (k, v) => S.t(k, v);
  // a key's name as people of that language write it: Right Ctrl -> 右 Ctrl
  const keyName = (n) => (/^(zh|ja)/.test(S.lang) ? String(n).replace(/^Right (.+)$/, '右 $1') : n);
  const gb = (x) => (Math.round(x * 10) / 10).toFixed(1);

  // ---- the plan (airvibe.setup_plan): for the chosen languages and the window's language
  function wantPlan() {
    const key = S.languages.join(',') + '|' + S.lang;
    if (S.plan && S.planKey === key) return Promise.resolve(S.plan);
    if (S.planning && S.planning.key === key) return S.planning.promise;
    S.planError = ''; S.planErrorKind = '';
    const promise = api.plan(S.languages.join(','), S.lang, S.china).then((r) => {
      if (S.planning && S.planning.key === key) S.planning = null;
      if (!r || !r.ok) { S.planError = (r && r.error) || '?'; S.planErrorKind = (r && r.kind) || ''; render(); return null; }
      const changed = !S.plan || S.plan.recommended !== r.plan.recommended;
      S.plan = r.plan; S.planKey = key;
      if (changed || !S.engine) S.engine = rowKey(r.plan.engines.find((e) => e.status === 'recommended') || r.plan.engines[0]);
      if (!S.keys) S.keys = r.plan.keys_recommended;
      if (!S.agent) S.agent = r.plan.agent_recommended || 'none';
      if (!S.chinaTouched && r.plan.china_hint) {
        api.reachHf().then((ok) => { if (!S.chinaTouched) { S.china = !ok || S.chinaAuto; render(); } });
      }
      render();
      return r.plan;
    });
    S.planning = { key, promise };
    return promise;
  }
  const rowKey = (row) => row ? `${row.engine}|${row.model}` : '';
  const chosenRow = () => S.plan && S.plan.engines.find((r) => rowKey(r) === S.engine);

  // ---- the download
  function startDownload() {
    const row = chosenRow();
    if (!row) return;
    const choices = { engine: row.engine, languages: S.languages.join(','), china: S.china, totalGb: row.model_gb + row.packages_gb };
    S.started = choices;
    const call = S.progress.status === 'failed' ? api.retry(choices) : api.start(choices);
    call.then((p) => { if (p) { S.progress = p; render(); } });
  }
  api.onProgress((p) => { S.progress = p; if (S.page === 'done' && p.status === 'done') finishSetup(); render(); });
  const pct = () => {
    const p = S.progress;
    if (p.status === 'done') return 100;
    return p.total ? Math.max(1, Math.min(99, Math.floor((p.bytes / p.total) * 100))) : 0;
  };

  function finishSetup() {
    if (S.finishing || S.finish || S.progress.status !== 'done') return;
    S.finishing = true;
    api.finish({ keys: S.keys, agent: S.agent, workdir: S.workdir }).then((r) => { S.finish = r; S.finishing = false; render(); });
    render();
  }

  // ---- the microphone (nothing recorded: a level meter only)
  async function micStart() {
    if (S.mic.fake || S.mic.stream) return;
    if (!(await api.micAccess())) { S.mic.denied = true; render(); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: S.mic.device ? { deviceId: { exact: S.mic.device } } : true });
      S.mic.stream = stream;
      S.mic.devices = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'audioinput');
      const ctx = new AudioContext();
      const an = ctx.createAnalyser();
      an.fftSize = 512;
      ctx.createMediaStreamSource(stream).connect(an);
      const buf = new Float32Array(an.fftSize);
      S.mic.timer = window.setInterval(() => {
        an.getFloatTimeDomainData(buf);
        let sum = 0;
        for (const v of buf) sum += v * v;
        const level = Math.min(1, Math.sqrt(sum / buf.length) * 6);
        S.mic.level = level;
        if (level > 0.25) S.mic.heard = true;
        drawMeter();
      }, 60);
      render();
    } catch { S.mic.denied = true; render(); }
  }
  function micStop() {
    if (S.mic.timer) window.clearInterval(S.mic.timer);
    if (S.mic.stream) for (const tr of S.mic.stream.getTracks()) tr.stop();
    S.mic.stream = null; S.mic.timer = 0;
  }
  function drawMeter() {
    const bars = document.querySelectorAll('.meter i');
    const lit = Math.round(S.mic.level * bars.length);
    bars.forEach((b, i) => b.classList.toggle('lit', i < lit));
    const st = $('micState');
    if (st) { st.textContent = S.mic.heard ? t('setup.mic.heard') : t('setup.mic.quiet'); st.className = S.mic.heard ? 'ok-text' : 'muted'; }
  }

  // ---- macOS: Accessibility
  function watchTrust(on) {
    if (S.trustTimer) { window.clearInterval(S.trustTimer); S.trustTimer = 0; }
    if (!on) return;
    const check = () => api.macTrusted().then((ok) => { if (ok !== S.trusted) { S.trusted = ok; render(); } });
    check();
    S.trustTimer = window.setInterval(check, 1500);
  }

  // ---- pages
  const option = (o) => `<div class="opt${o.on ? ' on' : ''}${o.off ? ' off' : ''}" tabindex="${o.off ? -1 : 0}" data-pick="${esc(o.pick)}">
      <span class="radio"></span><div class="title">${o.title}</div><div class="side">${o.side || ''}</div>
      ${o.desc ? `<div class="desc">${o.desc}</div>` : ''}</div>`;
  const loading = (text) => `<div class="loading"><span class="spinner"></span>${esc(text)}</div>`;
  const progressSteps = () => {
    const st = S.progress.steps || {};
    const cls = (id) => ({ start: 'run', done: 'done', skip: 'done', fail: 'fail' })[st[id]] || '';
    const checkCls = S.finish ? (S.finish.ok ? 'done' : 'fail') : (S.finishing ? 'run' : '');
    return `<ul class="steps-list">
      <li class="${cls('python')}"><span class="st"></span>${esc(t('setup.dl.python'))}</li>
      <li class="${cls('packages')}"><span class="st"></span>${esc(t('setup.dl.packages'))}</li>
      <li class="${cls('model')}"><span class="st"></span>${esc(t('setup.dl.model'))}${chosenRow() ? ` <span class="muted">· ${esc(chosenRow().name)}</span>` : ''}</li>
      <li class="${checkCls}"><span class="st"></span>${esc(t('setup.dl.check'))}</li></ul>`;
  };
  const bar = () => `<div class="bar" id="bigbar"><i></i></div>
    <div class="muted">${esc(t('setup.dl.bar', { done: gb(S.progress.bytes / 1e9), total: gb(S.progress.total / 1e9) }))}</div>`;

  const PAGE = {
    welcome: () => `<div class="hero"><img src="../icons/app.png" alt="">
        <h1>${esc(t('setup.welcome.title'))}</h1><p class="lead">${esc(t('setup.welcome.body'))}</p>
        <div class="steps">${esc(t('setup.welcome.steps'))}</div></div>`,
    languages: () => {
      const chip = ([code, name]) => `<button type="button" class="chip${S.languages.includes(code) ? ' on' : ''}" data-lang="${code}">${esc(name)}</button>`;
      const extra = MORE.filter(([c]) => S.more || S.languages.includes(c));
      return `<h1>${esc(t('setup.lang.title'))}</h1><p class="lead">${esc(t('setup.lang.hint'))}</p>
        <div class="chips">${COMMON.map(chip).join('')}${extra.map(chip).join('')}</div>
        ${S.more ? '' : `<p><button type="button" class="link" id="more">${esc(t('setup.lang.more'))} ›</button></p>`}
        ${S.languages.length ? '' : `<p class="warn">${esc(t('setup.lang.none'))}</p>`}`;
    },
    engine: () => {
      const head = `<h1>${esc(t('setup.engine.title'))}</h1>`;
      // Python did not download (offline, or GitHub blocked as often in mainland China) or the check failed: why, the
      // mirrors, try again, the log, or later (the window opens again at the next start); never a page without a way on
      if (S.planError) {
        const python = S.planErrorKind === 'python';
        return `${head}<div class="box"><p class="err">${esc(python ? t('setup.engine.pythonFailed') : t('setup.engine.failed', { error: S.planError }))}</p>
          ${python ? `<p class="muted">${esc(S.planError)}</p>` : ''}
          <label class="toggle"><input type="checkbox" id="china"${S.china ? ' checked' : ''}><span>${esc(t('setup.engine.china'))}
            <span class="muted"> · ${esc(t('setup.engine.chinaHint'))}</span></span></label>
          <p><button type="button" id="replan">${esc(t('setup.dl.retry'))}</button> <button type="button" class="ghost" id="log">${esc(t('setup.done.log'))}</button>
            <button type="button" class="ghost" id="later">${esc(t('setup.engine.closeLater'))}</button></p>
          <p class="note">${esc(t('setup.engine.laterNote'))}</p></div>`;
      }
      if (!S.plan || S.planKey !== S.languages.join(',') + '|' + S.lang) return head + loading(t('setup.engine.checking'));
      const m = S.plan.machine || {};
      const gpu = m.gpu ? t('setup.engine.gpu', { name: String(m.gpu.name).replace(/^NVIDIA GeForce /, ''), vram: m.gpu.vram_gb }) : t('setup.engine.noGpu');
      const rows = S.plan.engines.map((r) => option({
        pick: rowKey(r), on: rowKey(r) === S.engine, off: r.status === 'too_heavy',
        title: `${esc(r.name)}${r.status === 'recommended' ? `<span class="badge">${esc(t('setup.engine.recommended'))}</span>` : ''}`,
        side: esc(t('setup.engine.size', { total: gb(r.model_gb + r.packages_gb), model: gb(r.model_gb) })),
        desc: esc(t(`setup.engine.${ENGINE_TEXT(r)}`)) + (r.status === 'too_heavy' && r.warn ? `<br><span class="warn">${esc(r.warn.text)}</span>` : ''),
      })).join('');
      return `${head}<div class="pc">💻 ${esc(t('setup.engine.pc', { ram: Math.round(m.ram_gb || 0), gpu, threads: m.cpu_threads || '?' }))}</div>
        <div class="options">${rows}</div>
        <div class="why">${esc(S.plan.reason)}</div>
        <label class="toggle"><input type="checkbox" id="china"${S.china ? ' checked' : ''}><span>${esc(t('setup.engine.china'))}
          <span class="muted"> · ${esc(t('setup.engine.chinaHint'))}</span></span></label>
        <p class="note">${esc(t('setup.engine.later'))}</p>`;
    },
    keys: () => {
      const keys = (S.plan && S.plan.keys) || [];
      const kb = (name) => name ? `<kbd>${esc(keyName(name))}</kbd>` : '';
      const rows = keys.map((k) => option({
        pick: k.id, on: S.keys === k.id,
        title: t(`setup.keys.${k.id}`, { talk: kb(k.talk_name), dictate: kb(k.dictate_name) }) + (S.plan.keys_recommended === k.id ? `<span class="badge">${esc(t('setup.engine.recommended'))}</span>` : ''),
        desc: S.plan.chinese_ime && /shift/.test(k.talk + k.dictate) ? `<span class="warn">⚠ ${esc(t('setup.keys.ime'))}</span>` : '',
      })).join('');
      return `<h1>${esc(t('setup.keys.title'))}</h1><p class="lead">${esc(t('setup.keys.hint'))}</p>
        <div class="options">${rows || loading(t('setup.engine.checking'))}</div><p class="note">${esc(t('setup.keys.later'))}</p>`;
    },
    agent: () => {
      const agents = ((S.plan && S.plan.agents) || []).filter((a) => a.supported);
      const status = (a) => !a.installed ? `<span class="badge soft">${esc(t('setup.agent.missing'))}</span>`
        : a.signed_in === true ? `<span class="badge ok">${esc(t('setup.agent.signedIn'))}</span>`
        : a.signed_in === false ? `<span class="badge need">${esc(t('setup.agent.needsSignIn'))}</span>`
        : `<span class="badge ok">${esc(t('setup.agent.found'))}</span>`;
      const rows = agents.map((a) => option({
        pick: a.agent, on: S.agent === a.agent, off: !a.installed,
        title: esc(a.title) + (S.plan.agent_recommended === a.agent ? `<span class="badge">${esc(t('setup.engine.recommended'))}</span>` : ''),
        side: status(a),
      })).join('') + option({ pick: 'none', on: S.agent === 'none', title: esc(t('setup.agent.none')) });
      // where the agent works: the engine's default folder unless one is chosen here (also later in settings)
      const folder = `<div class="box">${esc(t('setup.agent.folder'))}: <code>${esc(S.workdir || S.defaultWorkdir)}</code>
        <button type="button" class="ghost" id="pickFolder">${esc(t('setup.agent.folderPick'))}</button>
        <div class="muted">${esc(t(S.workdir ? 'setup.agent.folderChosen' : 'setup.agent.folderDefault'))}</div></div>`;
      return `<h1>${esc(t('setup.agent.title'))}</h1><p class="lead">${esc(t('setup.agent.hint'))}</p><div class="options">${rows}</div>${folder}`;
    },
    mic: () => {
      const devices = S.mic.devices.map((d) => `<option value="${esc(d.deviceId)}"${d.deviceId === S.mic.device ? ' selected' : ''}>${esc(d.label || d.deviceId)}</option>`).join('');
      return `<h1>${esc(t('setup.mic.title'))}</h1><p class="lead">${esc(t('setup.mic.hint'))}</p>
        <div class="box">${S.mic.denied ? `<p class="err">${esc(t('setup.mic.denied'))}</p>` : `
          ${devices ? `<select id="micDevice">${devices}</select>` : ''}
          <div class="meter">${'<i></i>'.repeat(32)}</div>
          <div id="micState" class="muted">${esc(t('setup.mic.quiet'))}</div>`}</div>`;
    },
    access: () => `<h1>${esc(t('setup.access.title'))}</h1><p class="lead">${esc(t('setup.access.body'))}</p>
        <div class="box"><p>${esc(t('setup.access.how'))}</p>
        <p>${S.trusted ? `<span class="badge ok">✓ ${esc(t('setup.access.ok'))}</span>`
          : `<button type="button" id="openAccess">${esc(t('setup.access.open'))}</button> <span class="muted">${esc(t('setup.access.waiting'))}</span>`}</p></div>`,
    done: () => {
      const p = S.progress;
      if (p.status === 'failed') {
        return `<h1>${esc(t('setup.dl.title'))}</h1>${progressSteps()}
          <div class="box"><p class="err">${esc(t('setup.dl.failed', { error: p.error || '?' }))}</p><p class="muted">${esc(t('setup.dl.failedHint'))}</p>
          <label class="toggle"><input type="checkbox" id="china"${S.china ? ' checked' : ''}><span>${esc(t('setup.engine.china'))}</span></label>
          <p><button type="button" id="retry">${esc(t('setup.dl.retry'))}</button> <button type="button" class="ghost" id="log">${esc(t('setup.done.log'))}</button></p></div>`;
      }
      if (!S.finish) {
        return `<h1>${esc(p.status === 'done' ? t('setup.done.waiting') : t('setup.dl.title'))}</h1>${progressSteps()}
          ${p.status === 'done' ? '' : bar()}<p class="note">${esc(t('setup.dl.background'))}</p>`;
      }
      if (!S.finish.ok) {
        return `<h1>${esc(t('setup.done.title'))}</h1>${progressSteps()}<div class="box"><p class="err">${esc(t('setup.done.failed', { error: S.finish.error || '?' }))}</p>
          <p><button type="button" class="ghost" id="log">${esc(t('setup.done.log'))}</button></p></div>`;
      }
      const k = ((S.plan && S.plan.keys) || []).find((x) => x.id === S.keys);
      return `<div class="hero"><img src="../icons/app.png" alt=""><h1>${esc(t('setup.done.title'))}</h1>
        <p class="lead big">${doneHold(k)}</p>
        <p class="lead">${esc(t(mac ? 'setup.done.menubar' : 'setup.done.tray'))}</p>
        <p class="badge ok check">✓ ${esc(t('setup.done.check', { heard: S.finish.heard }))}</p>
        <label class="toggle"><input type="checkbox" id="autostart"${S.autostart ? ' checked' : ''}><span>${esc(t(mac ? 'setup.done.autostartMac' : 'setup.done.autostartWin'))}</span></label></div>`;
    },
  };

  // the finish page's one sentence: talk to the agent, or with no agent chosen, dictate (the dictation key, or with one
  // key "输入" first: what the engine types instead of sending to an agent)
  const doneHold = (k) => {
    const kbd = (name) => `<kbd>${esc(keyName(name || '?'))}</kbd>`;
    if (S.agent !== 'none') return t('setup.done.hold', { key: kbd(k && k.talk_name) });
    if (k && k.dictate_name) return t('setup.done.holdDictate', { key: kbd(k.dictate_name) });
    return t('setup.done.holdType', { key: kbd(k && k.talk_name) });
  };

  // ---- the frame: steps, language, footer
  function render() {
    document.documentElement.lang = S.lang;
    document.title = t('setup.title');
    const at = PAGES.indexOf(S.page);
    // every step a dot, the current one with its name (the names of all seven do not fit beside the language)
    $('rail').innerHTML = PAGES.map((p, i) => `<li class="${i < at ? 'done' : i === at ? 'now' : ''}" title="${esc(t(`setup.step.${p}`))}"><span class="dot"></span>${i === at ? esc(t(`setup.step.${p}`)) : ''}</li>`).join('');
    $('langs').innerHTML = UI.map(([code, name]) => `<button type="button" data-ui="${code}" class="${code === S.lang ? 'on' : ''}">${name}</button>`).join('');
    $('page').innerHTML = PAGE[S.page]();
    const big = document.querySelector('#bigbar > i');
    if (big) /** @type {HTMLElement} */ (big).style.setProperty('--pct', pct() + '%');
    // footer: the download's progress on the pages between the engine and the end
    const mini = $('mini');
    const p = S.progress;
    if (S.page !== 'done' && p.status !== 'idle') {
      mini.innerHTML = p.status === 'failed' ? `<span class="err">⚠ ${esc(t('setup.dl.stoppedMini'))}</span>`
        : p.status === 'done' ? `<span class="ok-text">✓ ${esc(t('setup.dl.done'))}</span>`
        : `<div class="bar"><i></i></div><span>${esc(t('setup.dl.mini', { pct: pct() }))}</span>`;
      const i = mini.querySelector('.bar > i');
      if (i) /** @type {HTMLElement} */ (i).style.setProperty('--pct', pct() + '%');
    } else mini.innerHTML = '';
    const back = $('back'); const next = /** @type {HTMLButtonElement} */ ($('next'));
    back.textContent = t('setup.back');
    back.style.visibility = at > 0 && S.page !== 'done' ? 'visible' : 'hidden';
    next.textContent = S.page === 'welcome' ? t('setup.welcome.start') : S.page === 'done' ? t('setup.done.launch') : t('setup.next');
    next.disabled = (S.page === 'languages' && !S.languages.length) || (S.page === 'engine' && !chosenRow())
      || (S.page === 'done' && !(S.finish && S.finish.ok));
    if (S.page === 'mic' && !S.mic.denied) drawMeter();
  }

  function go(page) {
    if (S.page === 'mic' && page !== 'mic') micStop();
    if (S.page === 'access') watchTrust(false);
    S.page = page;
    if (page === 'engine' || page === 'keys' || page === 'agent') wantPlan();
    if (page === 'mic') micStart();
    if (page === 'access') watchTrust(true);
    if (page === 'done') { api.autostart().then((on) => { S.autostart = Boolean(on); render(); }); finishSetup(); }
    render();
  }

  $('next').addEventListener('click', () => {
    const at = PAGES.indexOf(S.page);
    if (S.page === 'done') { api.launch({ autostart: S.autostart }); return; }
    if (S.page === 'engine' && S.progress.status !== 'running' && S.progress.status !== 'done') startDownload();
    go(PAGES[at + 1]);
  });
  $('back').addEventListener('click', () => { const at = PAGES.indexOf(S.page); if (at > 0) go(PAGES[at - 1]); });
  document.addEventListener('click', (e) => {
    const el = /** @type {HTMLElement} */ (e.target);
    const ui = el.closest('[data-ui]');
    if (ui) { S.lang = ui.getAttribute('data-ui'); S.t = I.makeT(boot.tables, S.lang, { mac }); if (S.plan) wantPlan(); render(); return; }
    const chip = el.closest('[data-lang]');
    if (chip) {
      const code = chip.getAttribute('data-lang');
      S.languages = S.languages.includes(code) ? S.languages.filter((c) => c !== code) : [...S.languages, code];
      render(); return;
    }
    if (el.id === 'more') { S.more = true; render(); return; }
    const opt = el.closest('.opt');
    if (opt && !opt.classList.contains('off')) {
      const v = opt.getAttribute('data-pick');
      if (S.page === 'engine' && S.progress.status !== 'running' && S.progress.status !== 'done') S.engine = v;
      if (S.page === 'keys') S.keys = v;
      if (S.page === 'agent') S.agent = v;
      render(); return;
    }
    if (el.id === 'openAccess') api.openAccessibility();
    if (el.id === 'retry') { startDownload(); render(); }
    if (el.id === 'replan') { S.planError = ''; render(); wantPlan(); }
    if (el.id === 'later') api.later();
    if (el.id === 'log') api.openLog();
    if (el.id === 'pickFolder') api.pickFolder(S.workdir || S.defaultWorkdir).then((f) => { if (f) { S.workdir = f; render(); } });
  });
  document.addEventListener('change', (e) => {
    const el = /** @type {HTMLInputElement} */ (e.target);
    if (el.id === 'china') { S.china = el.checked; S.chinaTouched = true; }
    if (el.id === 'autostart') S.autostart = el.checked;
    if (el.id === 'micDevice') { S.mic.device = el.value; micStop(); micStart(); }
  });
  document.addEventListener('keydown', (e) => {
    const el = /** @type {HTMLElement} */ (e.target);
    if ((e.key === 'Enter' || e.key === ' ') && el.classList && el.classList.contains('opt')) { e.preventDefault(); el.click(); }
  });

  // the screenshots (window.js shots): each page with the fake plan, the download part-way or finished
  window.airvibeSetupTest = {
    // an end-to-end check without the microphone: the meter shows a made-up level, no stream is opened
    fakeMic: () => { S.mic = { ...S.mic, fake: true, level: 0.5, heard: true }; },
    state: () => ({ page: S.page, engine: S.engine, keys: S.keys, agent: S.agent, progress: S.progress, finish: S.finish, planError: S.planError }),
    pages: () => [...PAGES.slice(0, -1), 'done-progress', 'done', 'done-noagent', 'engine-failed'],
    show: async (page, lang) => {
      S.lang = lang; S.t = I.makeT(boot.tables, lang, { mac });
      S.languages = ['zh', 'en'];
      await wantPlan();
      S.engine = rowKey(S.plan.engines.find((e) => e.status === 'recommended'));
      S.keys = S.plan.keys_recommended; S.agent = S.plan.agent_recommended;
      S.mic = { ...S.mic, fake: true, level: 0.55, heard: true, devices: [{ deviceId: 'a', label: 'Microphone (Realtek(R) Audio)' }], device: 'a' };
      const later = ['keys', 'agent', 'mic', 'access', 'done-progress', 'done'].includes(page);
      S.progress = later ? { status: 'running', steps: { python: 'done', packages: 'done', model: 'start' }, bytes: 4.1e9, total: 7.9e9 }
        : { status: 'idle', steps: {}, bytes: 0, total: 0 };
      S.finish = null; S.finishing = false;
      if (page === 'done' || page === 'done-noagent') {
        S.progress = { status: 'done', steps: { python: 'done', packages: 'done', model: 'done' }, bytes: 7.9e9, total: 7.9e9 };
        S.finish = { ok: true, heard: 100 }; S.autostart = true;
      }
      S.planError = ''; S.planErrorKind = '';
      if (page === 'engine-failed') { S.planError = 'uv venv failed (exit 2)'; S.planErrorKind = 'python'; S.china = false; }
      if (page === 'done-noagent') S.agent = 'none';
      S.page = page === 'done-progress' || page === 'done-noagent' ? 'done' : page === 'engine-failed' ? 'engine' : page;
      render();
      if (S.page === 'mic') drawMeter();
    },
  };

  render();
  api.defaultWorkdir().then((d) => { S.defaultWorkdir = d || ''; render(); });
  // Python and the plan while the welcome page is read; from the mainland China mirror when GitHub (Python's source)
  // does not answer, unless the mirrors were set by hand meanwhile
  api.reachPython().then((ok) => {
    if (!ok && !S.chinaTouched) { S.china = true; S.chinaAuto = true; }
    wantPlan();
  });
})();
