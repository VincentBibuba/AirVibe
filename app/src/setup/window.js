// The first-launch setup window: the main-process side. It shows the window, answers
// its questions (the PC and the engines from airvibe.setup_plan, run with a bare Python 3.12), runs the download
// (runtime.js) in the background while the window asks the keys, the agent and the microphone, then applies those
// choices and runs the self-test. `open()` resolves with { launch, autostart } when the user starts the app, or
// null when the window was closed first (the next start opens it again; the download resumes).
'use strict';

const fs = require('fs');
const path = require('path');

/** the size on disk of a folder tree (an estimate: hard links count each time) */
async function dirSize(dir) {
  let total = 0;
  const walk = async (d) => {
    let entries;
    try { entries = await fs.promises.readdir(d, { withFileTypes: true }); } catch { return; }
    for (const e of entries) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) await walk(p);
      else if (e.isFile()) { try { total += (await fs.promises.stat(p)).size; } catch { /* gone meanwhile */ } }
    }
  };
  await walk(dir);
  return total;
}

/**
 * @param {{ electron: any, runtime: any, base: { dataDir: string, engineDir: string, uv: string, version: string,
 *   launcher?: string }, runStep: Function, systemLocale: string, fake?: any, log?: (t: string) => void,
 *   isAutostart?: () => boolean, shots?: string, appDir?: string }} deps
 */
function makeSetup(deps) {
  const { electron, runtime, base, fake } = deps;
  const { BrowserWindow, ipcMain, shell, systemPreferences } = electron;
  const log = deps.log || (() => {});
  const run = fake ? fake.makeRun(deps.shots ? 50 : 700) : deps.runStep;
  const platform = process.platform;
  const job = { status: 'idle', steps: /** @type {Record<string, string>} */ ({}), error: '', fix: '', bytes: 0, total: 0,
    res: null, promise: null, choices: null };
  let win = null;
  let prep = null;
  let finishing = null;
  let resolveOpen = null;

  const send = (channel, v) => { if (win && !win.isDestroyed()) win.webContents.send(channel, v); };
  const snapshot = () => ({ status: job.status, steps: job.steps, error: job.error, fix: job.fix, bytes: job.bytes, total: job.total });
  const opts = (extra) => ({ ...base, ...extra });
  const logFile = path.join(base.dataDir, 'setup.log');
  const line = (t) => { log(t); try { fs.appendFileSync(logFile, t + '\n'); } catch { /* the folder may not exist yet */ } };

  // Python 3.12 from uv's source (GitHub), or from the mainland China mirror when asked; a failed try is not kept, so
  // the window's "Try again" downloads again (with the mirror if it was turned on meanwhile)
  function python(china) {
    if (!prep) prep = runtime.ensurePython(opts({ china }), run, { line });
    return prep;
  }

  async function plan(languages, lang, china) {
    if (fake) return fake.plan(languages, lang, china);
    const r = await python(Boolean(china));
    if (r.code) {
      prep = null;
      throw Object.assign(new Error(r.error || 'Python 3.12 did not install'), { kind: 'python' });
    }
    const args = ['-m', 'airvibe.setup_plan', '--lang', lang];
    if (languages) args.push('--languages', languages);
    const out = await run(runtime.paths(base.dataDir).python, args,
      { env: runtime.stepEnv(process.env, base.dataDir, false), cwd: base.engineDir, line: (t) => { if (!t.startsWith('{')) line(t); } });
    if (out.code !== 0) throw new Error(`airvibe.setup_plan failed (exit ${out.code})`);
    return JSON.parse(String(out.out).trim().split(/\r?\n/).pop());
  }

  // whether a site answers within 3 s, through the system's proxy settings (Electron's net) as the browser would
  async function reach(url) {
    if (fake) return fake.reach ? fake.reach(url) : true;
    const get = (electron.net && electron.net.fetch) || fetch;
    try { await get(url, { method: 'HEAD', signal: AbortSignal.timeout(3000) }); return true; } catch { return false; }
  }

  // the bytes on disk against the expected size, while the download runs
  async function measure() {
    const p = runtime.paths(base.dataDir);
    const dirs = [p.runtime, path.join(base.dataDir, 'cache'), p.pythonDir, path.join(base.dataDir, 'models')];
    let bytes = 0;
    for (const d of dirs) bytes += await dirSize(d);
    return bytes;
  }
  function tick() {
    if (job.status !== 'running') return;
    measure().then((b) => {
      job.bytes = Math.min(b, job.total * 0.98);
      send('setup:progress', snapshot());
      setTimeout(tick, 1500);
    });
  }

  function start(choices) {
    if (job.status === 'running' || job.status === 'done') return snapshot();
    Object.assign(job, { status: 'running', steps: {}, error: '', fix: '', bytes: 0, res: null, choices,
      total: Math.max(0.1, Number(choices.totalGb) || 1) * 1e9 });
    const hooks = {
      line,
      step: (id, st, detail) => { job.steps[id] = st; if (st === 'fail') job.error = detail || ''; send('setup:progress', snapshot()); },
    };
    job.promise = runtime.setup(opts({ engine: choices.engine, languages: choices.languages, china: choices.china, agent: 'none', keys: '' }), run, hooks)
      .then((res) => {
        job.res = res;
        job.status = res.code === 0 ? 'done' : 'failed';
        if (res.code !== 0) { job.error = res.error || `exit ${res.code}`; job.fix = res.fix || ''; }
        if (res.code === 0) job.bytes = job.total;
        send('setup:progress', snapshot());
        return res;
      });
    tick();
    return snapshot();
  }

  async function finish(choices) {
    if (!job.promise) return { ok: false, error: 'the download has not started' };
    const res = await job.promise;
    if (!res || res.code !== 0) return { ok: false, error: job.error, fix: job.fix };
    const o = opts({ languages: job.choices.languages, china: job.choices.china, keys: choices.keys, agent: choices.agent,
      workdir: choices.workdir || '' });
    const applied = await runtime.applyChoices(o, run, { line });
    const rep = await runtime.report(o, { ...res, ...applied }, run, { line });
    const stt = ((rep.result || {}).selftest || {}).stt || {};
    return { ok: rep.code === 0, code: rep.code, heard: Math.round((stt.heard || 0) * 100), error: rep.result.error || '',
      agentStatus: applied.agentStatus };
  }

  function handlers() {
    const mine = (e) => win && !win.isDestroyed() && e.sender === win.webContents;
    const on = (name, fn) => {
      ipcMain.removeHandler(name);
      ipcMain.handle(name, (e, ...args) => (mine(e) ? fn(...args) : null));
    };
    on('setup:plan', (languages, lang, china) => plan(languages, lang, china).then((p) => ({ ok: true, plan: p }),
      (e) => ({ ok: false, error: String((e && e.message) || e), kind: (e && e.kind) || '' })));
    on('setup:start', (choices) => start(choices));
    on('setup:progress', () => snapshot());
    on('setup:retry', (choices) => { if (job.status === 'failed') job.status = 'idle'; return start(choices); });
    on('setup:finish', (choices) => {
      if (!finishing) finishing = finish(choices).finally(() => { finishing = null; });
      return finishing;
    });
    on('setup:reach-hf', () => reach('https://huggingface.co'));
    // where uv downloads Python from (python-build-standalone's releases)
    on('setup:reach-python', () => reach('https://github.com'));
    on('setup:later', () => { if (win && !win.isDestroyed()) win.close(); });
    on('setup:mic-access', async () => {
      if (platform !== 'darwin') return true;
      try { return await systemPreferences.askForMediaAccess('microphone'); } catch { return false; }
    });
    on('setup:mac-trusted', () => platform === 'darwin' ? systemPreferences.isTrustedAccessibilityClient(false) : true);
    on('setup:open-accessibility', () => shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility'));
    on('setup:open-log', () => shell.openPath(logFile));
    // the agent's project folder: the engine's default (Documents\<APP_DIR>, airvibe.vibe.default_workdir), and a folder
    // chosen in the system's dialog
    on('setup:default-workdir', () => { try { return path.join(electron.app.getPath('documents'), deps.appDir || electron.app.getName()); } catch { return ''; } });
    on('setup:pick-folder', async (current) => {
      if (fake && deps.shots) return '';
      const r = await electron.dialog.showOpenDialog(win, { properties: ['openDirectory', 'createDirectory'], defaultPath: current || undefined });
      return r.canceled || !r.filePaths.length ? '' : r.filePaths[0];
    });
    on('setup:autostart', () => (deps.isAutostart ? deps.isAutostart() : false));
    on('setup:launch', (choices) => {
      const r = resolveOpen; resolveOpen = null;
      if (r) r({ launch: true, autostart: Boolean(choices && choices.autostart) });
      if (win && !win.isDestroyed()) win.close();
    });
  }

  /** @returns {Promise<null | { launch: boolean, autostart: boolean }>} */
  function open() {
    fs.mkdirSync(base.dataDir, { recursive: true });
    runtime.startLog(logFile);
    handlers();
    win = new BrowserWindow({
      width: 820, height: 600, resizable: false, maximizable: false, fullscreenable: false, autoHideMenuBar: true,
      title: 'AirVibe', backgroundColor: '#0f1217', icon: path.join(__dirname, '..', 'icons', 'app.png'),
      show: !deps.shots, useContentSize: true,
      webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false,
        offscreen: Boolean(deps.shots) },
    });
    win.loadFile(path.join(__dirname, 'index.html'));
    return new Promise((resolve) => {
      resolveOpen = resolve;
      win.on('closed', () => { win = null; if (resolveOpen) { const r = resolveOpen; resolveOpen = null; r(null); } });
    });
  }

  // every page in each language as a PNG (AIRVIBE_SETUP_SHOTS=<folder>), off-screen, then the window closes
  async function shots(dir, langs = ['zh', 'ja', 'en']) {
    const opened = open();
    await new Promise((r) => win.webContents.once('did-finish-load', r));
    fs.mkdirSync(dir, { recursive: true });
    const pages = await win.webContents.executeJavaScript('window.airvibeSetupTest.pages()');
    const written = [];
    for (const lang of langs) {
      for (const [i, page] of pages.entries()) {
        await win.webContents.executeJavaScript(`window.airvibeSetupTest.show(${JSON.stringify(page)}, ${JSON.stringify(lang)})`);
        await new Promise((r) => setTimeout(r, 450));
        const img = await win.webContents.capturePage();
        const file = path.join(dir, `${lang}-${String(i + 1).padStart(2, '0')}-${page}.png`);
        fs.writeFileSync(file, img.toPNG());
        written.push(file);
      }
    }
    win.destroy();
    await opened;
    return written;
  }

  return { open, shots, start, finish, plan, snapshot };
}

module.exports = { makeSetup, dirSize };
