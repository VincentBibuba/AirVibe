// The engine's runtime for an installed app: uv, shipped with the app, brings Python 3.12 and the engine's
// packages for this PC into <data>/runtime, then `airvibe setup` writes the config and downloads the speech model.
// The same steps as setup.ps1 / install.sh in a clone, so both installs build the same environment. Used by
// the first-launch setup window and by the headless setup (`AirVibe.exe --setup=headless`, the silent installer's
// /SETUP). No Electron here: `run` (a process runner) is passed in, so tests use a fake.
'use strict';

const fs = require('fs');
const path = require('path');

// mainland China: the same mirrors as setup.ps1 -China
const CHINA = {
  HF_ENDPOINT: 'https://hf-mirror.com',
  UV_DEFAULT_INDEX: 'https://pypi.tuna.tsinghua.edu.cn/simple',
  UV_PYTHON_INSTALL_MIRROR: 'https://registry.npmmirror.com/-/binary/python-build-standalone',
};
const PYTHON = '3.12';
// the engine's own packages next to the speech engine's: Windows (setup.ps1) and macOS (install.sh); faster-whisper
// and huggingface_hub, which every install needs, come with the engine's own dependencies
const BASE_EXTRAS = { win32: 'win,llm,api,cpu,tts', darwin: 'llm,api,cpu,audio,tts' };
// the installers' exit codes (install.ps1): 0 done, 1 a step failed, 3 a prerequisite, 4 the model did not download, 6 not supported
const CODES = { ok: 0, failed: 1, prerequisite: 3, model: 4, selftest: 5, unsupported: 6 };

/** where everything goes, under the data folder */
function paths(dataDir, platform = process.platform) {
  const runtime = path.join(dataDir, 'runtime');
  const venv = path.join(runtime, 'venv');
  const bin = platform === 'win32' ? path.join(venv, 'Scripts') : path.join(venv, 'bin');
  const exe = platform === 'win32' ? '.exe' : '';
  return {
    runtime, venv,
    python: path.join(bin, 'python' + exe),
    airvibe: path.join(bin, 'airvibe' + exe),
    stamp: path.join(runtime, 'stamp.json'),
    env: path.join(runtime, 'env.json'),
    enginePath: path.join(dataDir, 'engine-path'),
    result: path.join(dataDir, 'install-result.json'),
    uvCache: path.join(dataDir, 'cache', 'uv'),
    pythonDir: path.join(dataDir, 'python'),
    hfHome: path.join(dataDir, 'cache', 'huggingface'),
  };
}

/** what the engine needs every time it starts (kept in runtime/env.json; the app adds it to the engine's env) */
function engineEnv(dataDir, china) {
  const p = paths(dataDir);
  return { HF_HOME: p.hfHome, ...(china ? { HF_ENDPOINT: CHINA.HF_ENDPOINT } : {}) };
}

/** the environment of every step: everything large in the data folder, mirrors when asked */
function stepEnv(base, dataDir, china) {
  const p = paths(dataDir);
  const env = { ...base };
  for (const k of ['VIRTUAL_ENV', 'PYTHONHOME', 'PYTHONPATH', 'CONDA_PREFIX', 'UV_PROJECT_ENVIRONMENT']) delete env[k];
  Object.assign(env, {
    AIRVIBE_DATA: dataDir, HF_HOME: p.hfHome, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1', UV_NO_PROGRESS: '1', NO_COLOR: '1',
  });
  // uv's cache and Python in the data folder too, unless the user keeps them somewhere already (as setup.ps1 does)
  if (!env.UV_CACHE_DIR) env.UV_CACHE_DIR = p.uvCache;
  if (!env.UV_PYTHON_INSTALL_DIR) env.UV_PYTHON_INSTALL_DIR = p.pythonDir;
  if (china) Object.assign(env, CHINA);
  return env;
}

/** what to do after a download failed (install-result.json's `fix`; the headless setup's reader is often an agent) */
function netFix(china) {
  return china ? 'check the network and try again'
    : 'check the network and try again; from mainland China turn on the download mirrors (the installer\'s /CHINA)';
}

// the system's "ANSI" code page by its language: what Windows' own error texts are in when a program writes them
// as bytes (uv's "由于目标计算机积极拒绝" came out as GBK)
function ansiCodepage(locale = Intl.DateTimeFormat().resolvedOptions().locale) {
  const l = String(locale || '').toLowerCase();
  if (/^zh-(tw|hk|mo)|^zh-hant/.test(l)) return 'big5';
  if (l.startsWith('zh')) return 'gbk';
  if (l.startsWith('ja')) return 'shift_jis';
  if (l.startsWith('ko')) return 'euc-kr';
  if (/^(ru|uk|be|bg|sr|mk)/.test(l)) return 'windows-1251';
  return 'windows-1252';
}

/**
 * A step's output stream as lines: push(bytes) gives the lines completed so far, end() the last one. A line is UTF-8
 * when it is valid UTF-8, else it is read in the system's code page; lines are cut at the newline byte, so a
 * character split between two reads stays whole.
 */
function lineDecoder(codepage = ansiCodepage()) {
  const utf8 = new TextDecoder('utf-8', { fatal: true });
  let legacy = null;
  try { legacy = new TextDecoder(codepage); } catch { legacy = null; }
  const text = (b) => {
    try { return utf8.decode(b); } catch { return legacy ? legacy.decode(b) : Buffer.from(b).toString('utf8'); }
  };
  let rest = Buffer.alloc(0);
  const cut = (b) => text(b).replace(/\r$/, '');
  return {
    push(chunk) {
      rest = Buffer.concat([rest, Buffer.isBuffer(chunk) ? chunk : Buffer.from(String(chunk), 'utf8')]);
      const lines = [];
      let at;
      while ((at = rest.indexOf(0x0a)) >= 0) { lines.push(cut(rest.subarray(0, at))); rest = rest.subarray(at + 1); }
      return lines;
    },
    end() { const last = rest.length ? [cut(rest)] : []; rest = Buffer.alloc(0); return last; },
  };
}

/** a new setup.log starts with a UTF-8 byte order mark: Notepad and PowerShell 5.1 then read uv's Chinese or Japanese
 * errors as written, not in the system's code page */
function startLog(file) {
  try { if (!fs.existsSync(file)) fs.writeFileSync(file, '﻿', 'utf8'); } catch { /* the folder is not writable: no log */ }
}

function readJson(file) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return null; }
}
function writeJson(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(value, null, 2) + '\n', 'utf8');
}

/**
 * Has the runtime been set up by this version of the app (from this engine folder)? 'ok', 'update' (set up by
 * another version: the packages step runs again, seconds from uv's cache) or 'missing'.
 */
function state(dataDir, { version, engineDir, platform = process.platform }) {
  const p = paths(dataDir, platform);
  const stamp = readJson(p.stamp);
  if (!stamp || !fs.existsSync(p.airvibe)) return 'missing';
  return stamp.version === version && stamp.engineDir === engineDir ? 'ok' : 'update';
}

class StepError extends Error {
  constructor(code, stage, message, fix = '') { super(message); this.code = code; this.stage = stage; this.fix = fix; }
}

/**
 * Set the runtime up, or bring it to this version.
 * o: { dataDir, engineDir, uv, version, platform, languages, engine, keys, agent, workdir, china, noModel, port, update }
 * hooks: { step(id, status, detail), line(text) }  (status: start | done | skip | fail)
 * run(exe, args, { env, cwd, line }) resolves { code, out } (out: stdout's text).
 * Resolves { code, stage, rec, agent, agentStatus, agentNote }.
 */
async function setup(o, run, hooks = {}) {
  const platform = o.platform || process.platform;
  const p = paths(o.dataDir, platform);
  const env = stepEnv(o.env || process.env, o.dataDir, o.china);
  const step = hooks.step || (() => {});
  const line = hooks.line || (() => {});
  const exec = async (exe, args, stage, code = CODES.failed, fix = '') => {
    line(`> ${path.basename(exe)} ${args.join(' ')}`);
    const r = await run(exe, args, { env, cwd: o.engineDir, line });
    if (r.code !== 0) throw new StepError(code, stage, `${path.basename(exe)} ${args[0]} failed (exit ${r.code})`, fix);
    return r.out || '';
  };
  const pip = (args, stage) => exec(o.uv, ['pip', 'install', '--python', p.python, ...args], stage, CODES.failed, netFix(o.china));
  const engineSpec = (extras) => `${o.engineDir}[${extras}]`;
  const old = readJson(p.stamp) || {};
  let stage = 'python';
  try {
    fs.mkdirSync(p.runtime, { recursive: true });
    if (path.isAbsolute(o.uv) && !fs.existsSync(o.uv)) throw new StepError(CODES.failed, 'python', `uv not found: ${o.uv}`, 'reinstall the app');

    step('python', 'start');
    if (fs.existsSync(p.python)) step('python', 'skip');
    else { await exec(o.uv, ['venv', p.venv, '--python', PYTHON], 'python', CODES.prerequisite, netFix(o.china)); step('python', 'done'); }

    stage = 'packages';
    step('packages', 'start');
    await pip(['-e', engineSpec(BASE_EXTRAS[platform] || BASE_EXTRAS.darwin)], stage);
    let rec = old.rec || null;
    if (!o.update || !rec) {
      const args = ['setup', '--recommend', '--stt', o.engine || 'auto'];
      if (o.languages) args.push('--languages', o.languages);
      const out = await exec(p.airvibe, args, stage);
      rec = JSON.parse(out.trim().split(/\r?\n/).pop() || '{}');
    }
    if (!rec.supported) throw new StepError(CODES.unsupported, 'machine', rec.why || 'this computer is not supported');
    // the speech engine's own packages: a CUDA PyTorch first, from its index alone (PyPI's Windows torch is a CPU build)
    if (rec.torch) {
      await pip(['torch', '--index-url', `https://download.pytorch.org/whl/${rec.torch_index}`], stage);
      await pip(['-e', engineSpec(rec.extra)], stage);
    } else if (rec.extra === 'gpu' || rec.extra === 'whisper') {  // Whisper: faster-whisper (and CUDA's libraries)
      await pip(['-e', engineSpec(rec.extra)], stage);
    }
    step('packages', 'done');

    let agent = old.agent || 'none';
    let agentStatus = old.agentStatus || 'none';
    let agentNote = '';
    if (!o.update) {
      stage = 'model';
      step('model', 'start');
      const args = ['setup', '--stt', rec.engine, '--no-skill'];  // the agent skill comes with the agent's step, if any
      if (o.languages) args.push('--languages', o.languages);
      if (o.keys) args.push('--keys', o.keys);
      if (o.port) args.push('--port', String(o.port));
      if (o.workdir) args.push('--workdir', o.workdir);  // the agent's project folder (else Documents\AirVibe)
      args.push(o.noModel ? '--no-download' : '--download');
      await exec(p.airvibe, args, stage, CODES.model, o.china ? 'try again later' : 'try again, or turn on the mainland China mirrors');
      step('model', o.noModel ? 'skip' : 'done');

      stage = 'agent';
      agent = !o.agent || o.agent === 'auto' ? rec.agent || 'none' : o.agent;
      if (agent !== 'none') {
        step('agent', 'start');
        const lines = [];
        const r = await run(p.airvibe, ['setup', '--agent', agent], { env, cwd: o.engineDir, line: (t) => { lines.push(t); line(t); } });
        agentStatus = r.code === 0 ? 'ready' : 'needs_user';
        if (r.code !== 0) agentNote = lines.slice(-4).join(' | ');
        step('agent', r.code === 0 ? 'done' : 'fail', agentNote);
      } else {
        agentStatus = 'none';
        step('agent', 'skip');
      }
    }

    // where the app finds the engine (<data>/engine-path, as install.sh writes it for the macOS app) and what the engine needs at each start
    fs.writeFileSync(p.enginePath, p.airvibe + '\n', 'utf8');
    writeJson(p.env, engineEnv(o.dataDir, o.china));
    writeJson(p.stamp, { version: o.version, engineDir: o.engineDir, rec, agent, agentStatus, at: new Date().toISOString() });
    return { code: CODES.ok, stage: 'done', rec, agent, agentStatus, agentNote };
  } catch (e) {
    const err = e instanceof StepError ? e : new StepError(CODES.failed, stage, String((e && e.message) || e));
    step(err.stage === 'machine' ? 'packages' : err.stage, 'fail', err.message);
    return { code: err.code, stage: err.stage, error: err.message, fix: err.fix };
  }
}

/** Python 3.12 alone (the setup window asks airvibe.setup_plan, standard library only, before any package is there) */
async function ensurePython(o, run, hooks = {}) {
  const p = paths(o.dataDir, o.platform || process.platform);
  if (fs.existsSync(p.python)) return { code: 0 };
  fs.mkdirSync(p.runtime, { recursive: true });
  const env = stepEnv(o.env || process.env, o.dataDir, o.china);
  const r = await run(o.uv, ['venv', p.venv, '--python', PYTHON], { env, cwd: o.engineDir, line: hooks.line || (() => {}) });
  return r.code === 0 ? { code: 0 }
    : { code: CODES.prerequisite, stage: 'python', error: `uv venv failed (exit ${r.code})`, fix: netFix(o.china) };
}

/** what the setup window asked after the download: the keys, the agent (kept in the stamp for later updates) */
async function applyChoices(o, run, hooks = {}) {
  const p = paths(o.dataDir, o.platform || process.platform);
  const env = stepEnv(o.env || process.env, o.dataDir, o.china);
  const line = hooks.line || (() => {});
  const out = { agent: 'none', agentStatus: 'none', agentNote: '' };
  if (o.keys) {
    const r = await run(p.airvibe, ['setup', '--keys', o.keys, '--no-skill'], { env, cwd: o.engineDir, line });
    if (r.code !== 0) out.keysError = `airvibe setup --keys failed (exit ${r.code})`;
  }
  if (o.workdir) {  // the agent's project folder, chosen in the window (empty: Documents\AirVibe, the engine's own)
    const r = await run(p.airvibe, ['setup', '--workdir', o.workdir, '--no-skill'], { env, cwd: o.engineDir, line });
    if (r.code !== 0) out.workdirError = `airvibe setup --workdir failed (exit ${r.code})`;
  }
  if (o.agent && o.agent !== 'none') {
    const lines = [];
    const r = await run(p.airvibe, ['setup', '--agent', o.agent], { env, cwd: o.engineDir, line: (t) => { lines.push(t); line(t); } });
    Object.assign(out, { agent: o.agent, agentStatus: r.code === 0 ? 'ready' : 'needs_user', agentNote: r.code === 0 ? '' : lines.slice(-4).join(' | ') });
  }
  const stamp = readJson(p.stamp);
  if (stamp) writeJson(p.stamp, { ...stamp, agent: out.agent, agentStatus: out.agentStatus });
  return out;
}

/**
 * The install summary (`python -m airvibe.install_report`, which also runs doctor and the self-test): written to
 * <data>/install-result.json; resolves { code, result }.
 */
async function report(o, res, run, hooks = {}) {
  const p = paths(o.dataDir, o.platform || process.platform);
  const env = stepEnv(o.env || process.env, o.dataDir, o.china);
  const write = (result) => { writeJson(p.result, result); return { code: result.code, result }; };
  if (!fs.existsSync(p.python)) {
    return write({ ok: false, code: res.code || CODES.failed, stage: res.stage, error: res.error || '', fix: res.fix || '' });
  }
  const args = ['-m', 'airvibe.install_report', '--code', String(res.code), '--stage', res.stage,
    '--engine', (res.rec && res.rec.engine) || o.engine || 'auto', '--app', 'installed'];
  if (o.languages) args.push('--languages', o.languages);
  if (res.agent) args.push('--backend', res.agent, '--backend-status', res.agentStatus || 'none');
  if (res.agentNote) args.push('--backend-note', res.agentNote);
  if (o.launcher) args.push('--launcher', o.launcher);
  if (res.code !== 0 || o.noModel || o.noSelftest) args.push('--no-selftest');
  const lines = [];
  const r = await run(p.python, args, { env, cwd: o.engineDir, line: (t) => { lines.push(t); (hooks.line || (() => {}))(t); } });
  const mark = [...lines, ...String(r.out || '').split(/\r?\n/)].reverse().find((t) => t.startsWith('AIRVIBE_INSTALL_RESULT '));
  let result = null;
  try { result = mark ? JSON.parse(mark.slice('AIRVIBE_INSTALL_RESULT '.length)) : null; } catch { result = null; }
  if (!result) result = { ok: false, code: res.code || CODES.failed, stage: res.stage, error: res.error || 'no summary', fix: res.fix || '' };
  if (res.code !== 0) { result.ok = false; result.code = res.code; }
  if (res.error) { result.error = result.error || res.error; result.fix = result.fix || res.fix || ''; }
  return write(result);
}

/**
 * The data folder the installer chose when it is not the default: one line in <appData>/<app>/data-dir, written
 * by the NSIS installer as UTF-16 with a byte order mark (NSIS cannot write UTF-8), or by hand as UTF-8.
 */
function readPointer(file) {
  let buf;
  try { buf = fs.readFileSync(file); } catch { return ''; }
  const text = buf[0] === 0xff && buf[1] === 0xfe ? buf.subarray(2).toString('utf16le')
    : buf.toString('utf8').replace(/^\uFEFF/, '');
  return text.trim();
}

/** the headless setup's flags: --languages=zh,en --engine=auto --keys=auto --agent=auto --workdir=<folder> --china ... */
function parseFlags(argv) {
  const o = { languages: '', engine: 'auto', keys: '', agent: 'auto', workdir: '', china: false, noModel: false, noSelftest: false, port: 0 };
  const names = { languages: 'languages', engine: 'engine', keys: 'keys', agent: 'agent', workdir: 'workdir', port: 'port' };
  for (const a of argv) {
    const m = /^--([a-z-]+)(?:=(.*))?$/.exec(a);
    if (!m) continue;
    if (m[1] === 'china') o.china = true;
    else if (m[1] === 'no-model') o.noModel = true;
    else if (m[1] === 'no-selftest') o.noSelftest = true;
    else if (names[m[1]] && m[2] !== undefined) o[names[m[1]]] = m[1] === 'port' ? Number(m[2]) || 0 : m[2];
  }
  return o;
}

module.exports = { readPointer, paths, engineEnv, stepEnv, state, setup, ensurePython, startLog, lineDecoder, ansiCodepage, applyChoices, report, parseFlags, CHINA, CODES, PYTHON };
