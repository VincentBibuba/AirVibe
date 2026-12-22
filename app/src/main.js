// AirVibe desktop shell: starts the Python engine, shows the overlay bar, owns tray and global hotkeys.
const { app, BrowserWindow, Tray, Menu, clipboard, dialog, globalShortcut, ipcMain, nativeImage, screen, shell, systemPreferences } = require('electron');
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const { childEnv } = require('./childenv');
const { makeClickThrough } = require('./clickthrough');
const { makeLoginItem } = require('./loginitem');
const { makeTrayText, trayTemplate, trayTooltip } = require('./tray');
const i18n = require('./i18n/i18n');

// A login item cannot carry environment variables, so it passes them as arguments. So do a start through WMI
// (Win32_Process.Create), which gets none of its caller's variables, and the clone's AirVibe.lnk (setup.ps1).
const ARG_ENV = { 'airvibe-data': 'AIRVIBE_DATA', 'hf-home': 'HF_HOME', 'airvibe-port': 'AIRVIBE_PORT', 'hf-endpoint': 'HF_ENDPOINT' };
for (const arg of process.argv) {
  const m = /^--(airvibe-data|hf-home|airvibe-port|hf-endpoint)=(.+)$/.exec(arg);
  if (m) process.env[ARG_ENV[m[1]]] = m[2];
}

const ROOT = path.resolve(__dirname, '..', '..');
const APP_DIR = 'AirVibe';  // the data folder under %LOCALAPPDATA% (the engine's airvibe.config.APP_DIR)
const DEFAULT_PORT = 8770;  // the engine's local API (airvibe.config.DEFAULT_PORT)
// an installed app: the data folder the installer was given, when it is not the default (%APPDATA%\<app>\data-dir)
const runtime = require('./setup/runtime');
if (!process.env.AIRVIBE_DATA && process.platform === 'win32') {
  const chosen = runtime.readPointer(path.join(app.getPath('appData'), APP_DIR, 'data-dir'));
  if (chosen) process.env.AIRVIBE_DATA = chosen;
}
const DATA_DIR = process.env.AIRVIBE_DATA ||
  (process.platform === 'win32' ? path.join(process.env.LOCALAPPDATA || app.getPath('home'), APP_DIR)
                                : path.join(app.getPath('appData'), APP_DIR));
// Electron's own folder: %APPDATA%\<APP_DIR> on Windows, inside the data folder elsewhere (where appData
// holds the data folder itself)
app.setPath('userData', process.platform === 'win32' ? path.join(app.getPath('appData'), APP_DIR) : path.join(DATA_DIR, 'app'));
// the engine: next to the app in a clone of the repository; a packaged app (the macOS .dmg) reads where the
// installer put it from <data>/engine-path (install.sh writes it), or AIRVIBE_ENGINE
function packagedEngine() {
  if (!app.isPackaged && process.env.AIRVIBE_SETUP !== '1') return '';  // AIRVIBE_SETUP=1: the setup window in a clone
  try { return fs.readFileSync(path.join(DATA_DIR, 'engine-path'), 'utf8').trim(); } catch { return ''; }
}
const engineExe = () => process.env.AIRVIBE_ENGINE || packagedEngine() ||
  path.join(ROOT, 'engine', '.venv', process.platform === 'win32' ? 'Scripts/airvibe.exe' : 'bin/airvibe');
// read again after the first-launch setup, which writes <data>/engine-path
let ENGINE_EXE = engineExe();
const PORT = Number(process.env.AIRVIBE_PORT || DEFAULT_PORT);

let overlay = null;
let tray = null;
let engine = null;
let token = '';
const hotkeysTaken = [];
/** @type {AirVibeState} */
// hidden from screen sharing: off until the user switches it on (then kept in overlay.json); AIRVIBE_PRIVACY=1 forces it on
const state = { vibe: true, announce: false, vibeAlways: false, vibeMode: 'auto', verbatim: false, clickThrough: false, clickThroughWhy: null, clickThroughAuto: true, privacy: process.env.AIRVIBE_PRIVACY === '1' };


const HOTKEYS = {
  'CommandOrControl+Alt+H': () => toggleOverlay(),
  'CommandOrControl+Alt+M': () => setClickThrough(!state.clickThrough),
  'CommandOrControl+Alt+Space': () => { if (!state.vibe) toggleVibe(true); api('POST', '/vibe/listen').catch((e) => send('error', String(e))); },
  'CommandOrControl+Alt+Shift+Space': () => setVibeAlways(!state.vibeAlways),
  'CommandOrControl+Alt+O': () => openConsole('vibe'),
  'CommandOrControl+Alt+S': () => openRegion(),  // drag a part of the screen: it goes with the next command
};
// The keys the settings window changes ([hotkeys] in config.toml / settings.json; the engine keeps them and says
// when they change): name -> what it does. `keys` holds the accelerator registered for each now ('' = none).
const KEY_ACTIONS = {
  shot: () => takeShot(),
};
// until the engine answers (airvibe.settings.HOTKEYS)
const KEY_DEFAULTS = { shot: 'Ctrl+F12' };
/** @type {Record<string, string>} */
const keys = {};
// a Mac reads Ctrl in these keys as Command, as the app's other shortcuts (CommandOrControl) and its words do
const realAccel = (a) => (process.platform === 'darwin' ? a.replace(/^Ctrl[+]/i, 'CommandOrControl+') : a);
/** @param {Record<string, string | undefined>} [want] @returns {string[]} the keys another app has taken */
function setKeys(want) {
  for (const name of Object.keys(KEY_ACTIONS)) {
    const accel = String((want || {})[name] ?? keys[name] ?? KEY_DEFAULTS[name]).trim();
    if (accel === keys[name]) continue;
    if (keys[name]) {  // let the old key go
      const at = hotkeysTaken.indexOf(keys[name]);
      if (at >= 0) hotkeysTaken.splice(at, 1); else globalShortcut.unregister(realAccel(keys[name]));
    }
    keys[name] = accel;
    if (!accel) continue;
    let ok = false;
    try { ok = globalShortcut.register(realAccel(accel), KEY_ACTIONS[name]); } catch { /* not an accelerator */ }
    if (!ok) { log('hotkey taken:', accel); hotkeysTaken.push(accel); send('error', `hotkey taken by another app: ${accel}`); }
  }
  buildTray();
  return Object.values(keys).filter((a) => hotkeysTaken.includes(a));  // the ones that do not work
}
async function loadKeys() {
  let v = {};
  try { v = (await api('GET', '/settings')).values; } catch { /* engine not up: the defaults */ }
  setKeys(Object.fromEntries(Object.keys(KEY_ACTIONS).map((name) => [name, v[`hotkeys.${name}`]])));
}
ipcMain.handle('airvibe:hotkeys', (_e, /** @type {Record<string, string>} */ want) => setKeys(want));

// what each fixed key does, for the settings window's list (it has the words; the keys are fixed here)
const HOTKEY_IDS = {
  'CommandOrControl+Alt+H': 'overlay', 'CommandOrControl+Alt+M': 'clickThrough', 'CommandOrControl+Alt+Space': 'talk',
  'CommandOrControl+Alt+Shift+Space': 'always', 'CommandOrControl+Alt+O': 'console', 'CommandOrControl+Alt+S': 'region',
};

function toggleVibe(on) {
  state.vibe = on;
  api('POST', '/vibe/active', { on }).catch(() => {});  // the engine's hold-to-talk key works only in vibe mode
  if (on && overlay && !overlay.isVisible()) overlay.showInactive();
  send('vibe-toggle', on);
  applySize();
  buildTray();
}

async function setVibeAlways(on) {
  if (on && !state.vibe) toggleVibe(true);
  try { await api('POST', '/vibe/continuous', { on }); state.vibeAlways = on; } catch (e) { send('error', String(e.message || e)); }
  buildTray();
}

async function setVibeMode(mode) {
  try { await api('POST', '/vibe/settings', { permission_mode: mode }); state.vibeMode = mode; } catch (e) { send('error', String(e.message || e)); }
  buildTray();
}
// the permission mode changed somewhere else (the settings window, the console): the tray's radio follows
ipcMain.on('airvibe:vibe-mode-state', (_e, mode) => { if (mode && state.vibeMode !== mode) { state.vibeMode = String(mode); buildTray(); } });

// "原样输入": dictation types exactly what was heard (no AI polish). The engine keeps it (settings.json); the
// overlay, the console and the settings window switch it too, and the overlay reports every change here.
async function setVerbatim(on) {
  try { state.verbatim = (await api('POST', '/vibe/verbatim', { on })).on; } catch (e) { send('error', String(e.message || e)); }
  buildTray();
}
async function loadVerbatim() {
  try { state.verbatim = Boolean((await api('GET', '/vibe/verbatim')).on); buildTray(); } catch { /* engine without it */ }
}
ipcMain.on('airvibe:verbatim-state', (_e, on) => { if (state.verbatim !== Boolean(on)) { state.verbatim = Boolean(on); buildTray(); } });

// "播报": AirVibe reads out finished work and questions; the engine keeps it (settings.json, default off) and
// the overlay reports every change, also one made by voice or in the settings window
async function setAnnounce(on) {
  try { state.announce = (await api('POST', '/vibe/announce', { on })).on; } catch (e) { send('error', String(e.message || e)); }
  buildTray();
}
ipcMain.on('airvibe:announce-state', (_e, on) => { if (state.announce !== Boolean(on)) { state.announce = Boolean(on); buildTray(); } });

// quiet hours: the tray's "sound on for now" shows inside a quiet window; the app asks the engine again when
// a window starts or ends (and the override with it), and after the settings window saves
let quietTimer = null;
async function loadQuiet(r) {
  try { r = r || await api('GET', '/quiet'); } catch { return; }  // engine not up, or without it
  state.quiet = { show: Boolean(r.on && (r.active || r.override)), override: Boolean(r.override) };
  buildTray();
  clearTimeout(quietTimer);
  const at = Math.min(...[r.until, r.next].filter(Boolean).map((x) => x * 1000)) - Date.now();
  if (Number.isFinite(at)) quietTimer = setTimeout(() => loadQuiet(), Math.max(1000, at + 1000));
}
async function setQuietOverride(on) {
  try { await loadQuiet(await api('POST', '/quiet/override', { on })); } catch (e) { send('error', String(e.message || e)); loadQuiet(); }
}

function log(...a) { console.log('[airvibe]', ...a); }

async function api(method, route, body) {
  const res = await fetch(`http://127.0.0.1:${PORT}${route}`, {
    method,
    headers: { 'content-type': 'application/json', 'x-airvibe-token': token },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `${res.status}`);
  return data;
}

async function waitForEngine(timeoutMs = 120000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/health`);
      if (r.ok) return true;
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 400));
  }
  return false;
}

// the engine's output goes to <data>/engine.log, which the error after repeated crashes names; the
// previous run's is kept as engine.log.1
const ENGINE_LOG = path.join(DATA_DIR, 'engine.log');
let engineLog = null;
function openEngineLog() {
  if (engineLog) return engineLog;
  try {
    fs.mkdirSync(DATA_DIR, { recursive: true });
    if (fs.existsSync(ENGINE_LOG)) fs.renameSync(ENGINE_LOG, ENGINE_LOG + '.1');
    engineLog = fs.createWriteStream(ENGINE_LOG, { flags: 'a' });
  } catch (e) { log('could not open the engine log', String(e)); }
  return engineLog;
}
// what the installed runtime needs at each start (<data>/runtime/env.json: HF_HOME, a mirror), unless already set
function engineEnv() {
  let env = {};
  try { env = JSON.parse(fs.readFileSync(runtime.paths(DATA_DIR).env, 'utf8')); } catch { return {}; }
  return Object.fromEntries(Object.entries(env).filter(([k, v]) => typeof v === 'string' && !process.env[k]));
}
function startEngine() {
  if (process.env.AIRVIBE_NO_SPAWN) return;
  engine = spawn(ENGINE_EXE, ['serve', '--port', String(PORT)], {
    // not as a child of the Claude / Orca session whose shell started the app (app/src/childenv.js)
    env: childEnv(process.env, { ...engineEnv(), AIRVIBE_DATA: DATA_DIR, PYTHONIOENCODING: 'utf-8' }),
    windowsHide: true,
  });
  engineError = '';
  engine.stdout.on('data', (d) => log('engine:', d.toString().trim()));
  engine.stderr.on('data', (d) => { log('engine!', d.toString().trim()); engineError = lastLine(d.toString()) || engineError; });
  const out = openEngineLog();
  if (out) { engine.stdout.on('data', (d) => out.write(d)); engine.stderr.on('data', (d) => out.write(d)); }
  // a program that is not there (a broken install) is a log line and the engine down, not an error dialog
  engine.on('error', (e) => log('engine did not start:', ENGINE_EXE, String(e)));
  engine.on('exit', (code) => {
    log('engine exited', code); engine = null;
    // why it stopped (a config.toml it cannot read names the line), on the overlay next to "engine offline"
    send('engine', { up: false, error: code ? engineError : '' }); onEngineExit();
  });
}
// the engine's last line on stderr: a Python error's last line is what went wrong
let engineError = '';
/** @param {string} text */
function lastLine(text) {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  return (lines[lines.length - 1] || '').slice(0, 400);
}

// The engine going down is restarted at once (at most five times in ten minutes).
let quitting = false;
const restarts = [];
function onEngineExit() {
  if (quitting || process.env.AIRVIBE_NO_SPAWN) return;
  const now = Date.now();
  while (restarts.length && now - restarts[0] > 10 * 60 * 1000) restarts.shift();
  if (restarts.length >= 5) { send('error', trayText.t('app.engineCrashing', { path: ENGINE_LOG })); return; }
  restarts.push(now);
  setTimeout(async () => {
    startEngine();
    const up = await waitForEngine();
    readToken();
    send('engine', { up, port: PORT, token });
    if (up) { api('POST', '/vibe/active', { on: state.vibe }).catch(() => {}); loadVerbatim(); }
    send('state', state);
    buildTray();
  }, 300);
}

function readToken() {
  try { token = fs.readFileSync(path.join(DATA_DIR, 'api-token'), 'utf8').trim(); } catch { token = ''; }
}

/**
 * to the windows that listen on `channel` (preload.js lets the channels of AirVibeEvents through)
 * @template {keyof AirVibeEvents} K
 * @param {K} channel
 * @param {AirVibeEvents[K]} payload
 */
function send(channel, payload) {
  if (overlay && !overlay.isDestroyed()) overlay.webContents.send(channel, payload);
  // the console follows the mode and the recording state too
  if (['state', 'vibe-toggle'].includes(channel) && consoleWin && !consoleWin.isDestroyed()) consoleWin.webContents.send(channel, payload);
  // the settings window's live switches (穿透模式 and the others) follow at once
  if (channel === 'state' && settingsWin && !settingsWin.isDestroyed()) settingsWin.webContents.send(channel, payload);
}

// Overlay size: the user drags the corner grip; height is the most it may take (it still shrinks to the
// content).
const SIZE_FILE = path.join(DATA_DIR, 'overlay.json');
/** @type {Record<'vibe', AirVibeSize>} */
const sizes = { vibe: { w: 920, h: 700 } };
// Vibe folded by hand (the overlay's 缩小 button): it starts folded until it is expanded. The pill (folded by hand
// or after a while without input, the renderer keeps the clock) stays inside the window, which keeps its width.
let folded = false;
try {
  const saved = JSON.parse(fs.readFileSync(SIZE_FILE, 'utf8'));
  for (const k of /** @type {const} */ (['vibe'])) if (saved[k]) sizes[k] = saved[k];
  folded = saved.folded === true;
  if (saved.privacy === true && process.env.AIRVIBE_PRIVACY !== '0') state.privacy = true;
} catch { /* first run: defaults */ }
function saveOverlay() {
  try { fs.writeFileSync(SIZE_FILE, JSON.stringify({ ...sizes, folded, privacy: state.privacy }, null, 1)); } catch (e) { log('could not save overlay size', String(e)); }
}
const modeKey = () => /** @type {const} */ ('vibe');  // this build has one mode
/** @param {AirVibeSize} s @returns {AirVibeSize} */
function clampSize(s) {
  const { workArea } = screen.getPrimaryDisplay();
  return { w: Math.round(Math.max(420, Math.min(workArea.width - 20, s.w))),
           h: Math.round(Math.max(120, Math.min(workArea.height - 20, s.h))) };
}
function applySize() {
  if (!overlay || overlay.isDestroyed()) return;
  const s = clampSize(sizes[modeKey()]);
  const w = s.w;
  const b = overlay.getBounds();
  // switching modes keeps the overlay centred where it was
  if (b.width !== w || b.height > s.h) {
    overlay.setBounds({ x: Math.round(b.x + (b.width - w) / 2), y: b.y, width: w, height: Math.min(b.height, s.h) });
  }
  send('overlay-size', s);
}

function createOverlay() {
  const { workArea } = screen.getPrimaryDisplay();
  const width = clampSize(sizes[modeKey()]).w;
  overlay = new BrowserWindow({
    width, height: 360,
    x: workArea.x + Math.round((workArea.width - width) / 2), y: workArea.y + 8,
    frame: false, transparent: true, resizable: true, skipTaskbar: true, hasShadow: false,
    alwaysOnTop: true, show: false, focusable: true, icon: path.join(__dirname, 'icons', 'app.png'),
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false },
  });
  overlay.setAlwaysOnTop(true, 'screen-saver');
  overlay.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  overlay.setContentProtection(state.privacy); // hidden from screen sharing and recording
  overlay.loadFile(path.join(__dirname, 'overlay', 'index.html'));
  // a smoke start (AIRVIBE_SMOKE, CI and the installer's check) creates the window but never shows it
  overlay.once('ready-to-show', () => { if (!process.env.AIRVIBE_SMOKE) overlay.showInactive(); }); // never take the focus from the window in front
  overlay.webContents.on('did-finish-load', () => {
    send('vibe-toggle', state.vibe);  // the overlay starts in the app's mode
    if (hotkeysTaken.length) send('error', `hotkey taken by another app: ${hotkeysTaken.join(', ')}`);
  });
  overlay.setIgnoreMouseEvents(true, { forward: true }); // until the pointer is over the panel
  overlay.on('closed', () => { overlay = null; });
  overlayFocusable = true; mouseTaken = null;
  applyClickThrough();
}

// Start with Windows (the tray checkbox). Off by default. Under the app's own name (app/src/loginitem.js), never
// Electron's shared "electron.app.Electron", so another Electron app's entry is neither overwritten nor deleted.
const LOGIN_NAME = APP_DIR;  // the product's name, as the installer's Run value
const loginItem = makeLoginItem({
  app, name: LOGIN_NAME, execPath: process.execPath, appPath: app.getAppPath(), packaged: app.isPackaged,
  platform: process.platform,
  args: () => [`--airvibe-data=${DATA_DIR}`, `--airvibe-port=${PORT}`, ...(process.env.HF_HOME ? [`--hf-home=${process.env.HF_HOME}`] : [])],
});
function startsWithWindows() {
  return loginItem.isOn();
}
function setStartWithWindows(on) {
  loginItem.set(on);
  buildTray();
}

// The console: a normal window (minimize, maximize, close) with everything the overlay has no room for:
// how session 0 hands work out, each session's whole run, timelines. The overlay stays as it is while the
// console is open.
let consoleWin = null;
function openConsole(tab) {
  if (consoleWin) {
    if (consoleWin.isMinimized()) consoleWin.restore();
    consoleWin.show(); consoleWin.focus();
    if (tab) consoleWin.webContents.send('console-tab', tab);
    return;
  }
  const { workArea } = screen.getPrimaryDisplay();
  consoleWin = new BrowserWindow({
    width: Math.min(1480, workArea.width - 40), height: Math.min(920, workArea.height - 40), minWidth: 1100, minHeight: 640,
    title: 'AirVibe Console', autoHideMenuBar: true, backgroundColor: '#0b0b0b', icon: path.join(__dirname, 'icons', 'app.png'),
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false },
  });
  consoleWin.setContentProtection(state.privacy); // it shows transcripts and code: keep it out of shares
  consoleWin.loadFile(path.join(__dirname, 'console', 'index.html'));
  if (tab) consoleWin.webContents.once('did-finish-load', () => consoleWin && consoleWin.webContents.send('console-tab', tab));
  consoleWin.on('closed', () => { consoleWin = null; });
}
ipcMain.handle('airvibe:open-console', () => openConsole('vibe'));

// Region screenshot: a dimmed layer over the screen under the mouse; drag a rectangle (Esc cancels). The rectangle
// is converted to physical pixels, the layer closes, then the engine grabs exactly that area.
let regionWin = null;
let regionDisplay = null;
function openRegion() {
  if (regionWin) return;
  regionDisplay = screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
  const b = regionDisplay.bounds;
  regionWin = new BrowserWindow({
    x: b.x, y: b.y, width: b.width, height: b.height, frame: false, transparent: true, resizable: false, movable: false,
    skipTaskbar: true, hasShadow: false, fullscreenable: false, alwaysOnTop: true, show: false,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false },
  });
  regionWin.setAlwaysOnTop(true, 'screen-saver');
  regionWin.setBounds(b);
  regionWin.loadFile(path.join(__dirname, 'region', 'index.html'));
  regionWin.once('ready-to-show', () => { regionWin.show(); regionWin.focus(); });
  regionWin.on('blur', () => { if (regionWin) regionWin.destroy(); });  // clicked elsewhere: give up
  regionWin.on('closed', () => { regionWin = null; });
}
ipcMain.handle('airvibe:region-done', async (_e, /** @type {AirVibeRegion | null} */ r) => {
  const d = regionDisplay;
  if (regionWin) regionWin.destroy();
  if (!r || !d) return;
  const dip = { x: d.bounds.x + Math.round(r.x), y: d.bounds.y + Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) };
  const px = process.platform === 'win32' ? screen.dipToScreenRect(null, dip)
    : { x: Math.round(dip.x * d.scaleFactor), y: Math.round(dip.y * d.scaleFactor), width: Math.round(dip.width * d.scaleFactor), height: Math.round(dip.height * d.scaleFactor) };
  await new Promise((res) => setTimeout(res, 150));  // the layer is gone before the grab
  try {
    await api('POST', '/screen/region', { left: px.x, top: px.y, width: px.width, height: px.height, target: 'vibe' });
  } catch (e) { send('error', String(e.message || e)); }
});

// The overlay's camera button: a screenshot of what the user is looking at. AirVibe's own windows must not be in
// it: with "Hide from screen sharing" on, Windows leaves them out of every capture already; with it off they
// are left out for this one grab (no flicker, unlike hiding them). The engine tells the overlay how it went.
let shooting = false;
async function takeShot() {
  if (shooting) return;
  shooting = true;
  const wins = () => [overlay, consoleWin, settingsWin].filter((w) => w && !w.isDestroyed());
  try {
    if (!state.privacy) {
      wins().forEach((w) => w.setContentProtection(true));
      await new Promise((res) => setTimeout(res, 150));  // the next frames are composed without them
    }
    await api('POST', '/screen/shot', { target: 'vibe' });
  } catch (e) {
    send('error', `📷 ${e.message || e}`);
  } finally {
    if (!state.privacy) wins().forEach((w) => w.setContentProtection(false));
    shooting = false;
  }
}
ipcMain.handle('airvibe:shot', () => takeShot());

// open a file or folder AirVibe wrote; only inside the data folder
ipcMain.handle('airvibe:open-path', async (_e, /** @type {string} */ p) => {
  const target = path.resolve(String(p || ''));
  if (!target.toLowerCase().startsWith(path.resolve(DATA_DIR).toLowerCase() + path.sep)) return 'outside the data folder';
  return shell.openPath(target);
});


// The settings window: every switch and value in one place (the overlay's ⚙ button, the tray's "Settings…").
let settingsWin = null;
function openSettings() {
  if (settingsWin) {
    if (settingsWin.isMinimized()) settingsWin.restore();
    settingsWin.show(); settingsWin.focus(); return;
  }
  const { workArea } = screen.getPrimaryDisplay();
  settingsWin = new BrowserWindow({
    width: Math.min(880, workArea.width - 40), height: Math.min(900, workArea.height - 40), minWidth: 560, minHeight: 420,
    title: 'AirVibe settings', autoHideMenuBar: true, backgroundColor: '#0f1217', icon: path.join(__dirname, 'icons', 'app.png'),
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false },
  });
  settingsWin.setContentProtection(state.privacy); // it shows models, folders and vocabulary: keep it out of shares
  settingsWin.loadFile(path.join(__dirname, 'settings', 'index.html'));
  settingsWin.on('closed', () => { settingsWin = null; });
}
ipcMain.handle('airvibe:open-settings', () => openSettings());
// a look slider of the settings window is moving: the overlay shows it at once; the saved value comes later from
// the engine (overlay_look)
ipcMain.on('airvibe:overlay-look', (_e, /** @type {AirVibeLook} */ look) => { if (look && typeof look === 'object') send('overlay-look', look); });
// the string table (app/src/i18n) for the windows; the settings window picks the language itself
ipcMain.handle('airvibe:strings', () => i18n.tables());
// a window's first line: the UI language now and the tables, synchronously, before its script runs
ipcMain.on('airvibe:i18n', (e) => { e.returnValue = { lang: trayText.lang(), system: SYSTEM_LOCALE, platform: process.platform, tables: i18n.tables() }; });
// the settings window saved something: the tray's language and the click-through rule follow at once
ipcMain.on('airvibe:settings-changed', () => { loadSettings(); });

function toggleOverlay() {
  if (!overlay) return createOverlay();
  if (overlay.isVisible()) overlay.hide(); else overlay.showInactive();
}

// Click-through: every click on the overlay goes to the window behind it, except on the small dot on its
// bar. On while a full-screen game is in front (the engine says so; [overlay] game_click_through), or switched by
// hand here; app/src/clickthrough.js decides, this applies it to the window. Off, the transparent parts still
// pass clicks through and the overlay takes them only over its panel.
const ct = makeClickThrough();
let overlayFocusable = true;
// Switched on by hand, click-through is kept across restarts ([overlay] click_through in settings.json): written
// here on every change of it (the tray, Ctrl+Alt+M, the settings window, the dot), read when the engine is up.
// null until it has been read: nothing is written before.
let keptManual = null;
function keepManual() {
  const now = ct.manualOn();
  if (keptManual === null || keptManual === now) return;
  const was = keptManual;
  keptManual = now;
  api('PUT', '/settings', { values: { 'overlay.click_through': now } }).catch(() => { keptManual = was; });  // the next change tries again
}
function applyClickThrough() {
  const focusable = ct.focusable();
  if (overlay && !overlay.isDestroyed() && focusable !== overlayFocusable) {
    overlayFocusable = focusable;
    // Never the focus while clicks pass through: a click on the dot must not take the keyboard from the game.
    // On Windows setFocusable(false) on a visible window ends with SetForegroundWindow on the next visible window
    // below it, focused or not (Electron: SetFocusable -> Focus(false) -> Deactivate); after a hotkey or a tray
    // click Windows allows that, and the game would lose the foreground. A hidden window is left alone, so the
    // overlay is hidden for the switch and shown again at once.
    const hideFor = !focusable && overlay.isVisible();
    if (hideFor) overlay.hide();
    overlay.setFocusable(focusable);
    overlay.setSkipTaskbar(true);  // Windows puts a window that becomes focusable back on the taskbar
    if (hideFor) overlay.showInactive();
  }
  keepManual();
  const on = ct.on(); const why = ct.why(); const auto = ct.auto();
  if (on === state.clickThrough && why === state.clickThroughWhy && auto === state.clickThroughAuto) return;
  Object.assign(state, { clickThrough: on, clickThroughWhy: why, clickThroughAuto: auto });
  mouseTaken = null; updateMouse();
  send('state', state);
  buildTray();
}
function setClickThrough(on) { ct.set(on); applyClickThrough(); }
// What is in front: asked of the engine, which reads the foreground window's size and program name. Nothing known
// (no engine, no window between two) keeps what was known.
let looking = false;
async function lookInFront() {
  if (looking || !token) return;
  if (keptManual === null) loadSettings();  // the engine was not up at start
  looking = true;
  try {
    const f = await api('GET', '/foreground');
    ct.setAuto(f.auto);
    // the user's own programs ([overlay] click_through_apps) switch it on while one is in front
    if (f.known) ct.foreground(f.game, f.listed, f.exe);
    applyClickThrough();
  } catch { /* engine down, or one without this route */ } finally { looking = false; }
}
setInterval(lookInFront, 700);

// What the app reads from the engine's settings: the UI language of the tray, the click-through switched on
// by hand before the last quit, the rule's switch. At start and whenever the settings window saved something.
// The UI language: 「界面和提示的语言」 when the user set it, else the system's (zh / ja / en), else English. A
// change rebuilds the tray and reloads the open windows, which read it when they load (the overlay catches up
// from the engine's event history).
let SYSTEM_LOCALE = '';  // set when the app is ready (app.getLocale() needs that on Windows)
const trayText = makeTrayText(i18n.tables());
async function loadSettings() {
  let v, explicit;
  try { const r = await api('GET', '/settings'); v = r.values || {}; explicit = r.explicit; } catch { return; }  // engine not up: as it was
  if (keptManual === null) {
    keptManual = Boolean(v['overlay.click_through']);
    if (keptManual) ct.set(true);
  }
  if (typeof v['overlay.game_click_through'] === 'boolean') ct.setAuto(v['overlay.game_click_through']);
  applyClickThrough();
  loadQuiet();
  if (trayText.set(v, { explicit })) {
    buildTray();
    for (const w of [overlay, consoleWin]) if (w && !w.isDestroyed()) w.webContents.reload();
  }
}

function setPrivacy(on) {
  state.privacy = on;
  saveOverlay();  // kept across restarts
  if (overlay) overlay.setContentProtection(on);
  if (settingsWin && !settingsWin.isDestroyed()) settingsWin.setContentProtection(on);
  if (consoleWin && !consoleWin.isDestroyed()) consoleWin.setContentProtection(on);
  send('state', state);
  buildTray();
}


const TRAY_EXT = process.platform === 'win32' ? '.ico' : '.png';  // the menu bar takes a PNG (and its @2x)
function buildTray() {
    const iconFile = path.join(__dirname, 'icons', 'tray' + TRAY_EXT);
  if (!tray) {
    tray = new Tray(nativeImage.createFromPath(iconFile));
    tray.on('click', () => toggleOverlay());
  } else {
    tray.setImage(nativeImage.createFromPath(iconFile));
  }
  tray.setToolTip(trayTooltip(state, trayText.t));
  tray.setContextMenu(Menu.buildFromTemplate(trayTemplate({
    s: state, keys, startWithWindows: startsWithWindows(), t: trayText.t,
    act: {
      talk: () => HOTKEYS['CommandOrControl+Alt+Space'](), vibeAlways: setVibeAlways, vibeMode: setVibeMode,
      announce: setAnnounce, quietOverride: setQuietOverride, vibeReset: () => api('POST', '/vibe/reset').catch(() => {}), verbatim: setVerbatim,
      overlay: toggleOverlay, clickThrough: setClickThrough, privacy: setPrivacy,
      console: () => openConsole('vibe'), shot: () => takeShot(), region: () => openRegion(),
      settings: () => openSettings(), startWithWindows: setStartWithWindows, quit: () => app.quit(),
    },
  })));
}

ipcMain.handle('airvibe:config', () => ({
  port: PORT, token, state, dataDir: DATA_DIR, startWithWindows: startsWithWindows(), keysTaken: [...hotkeysTaken],
  hotkeys: Object.keys(HOTKEYS).map((accel) => ({ accel, id: HOTKEY_IDS[accel] || accel, taken: hotkeysTaken.includes(accel) })),
}));
// the settings window's switches for what the tray also switches
ipcMain.handle('airvibe:privacy', (_e, on) => setPrivacy(Boolean(on)));
ipcMain.handle('airvibe:start-with-windows', (_e, on) => setStartWithWindows(Boolean(on)));
ipcMain.handle('airvibe:vibe-send', (_e, /** @type {string} */ text) => api('POST', '/vibe/send', { text }).catch((e) => send('error', String(e))));
ipcMain.handle('airvibe:vibe-listen', () => api('POST', '/vibe/listen').catch((e) => send('error', String(e))));
ipcMain.handle('airvibe:vibe-always', (_e, on) => setVibeAlways(Boolean(on)));
ipcMain.on('airvibe:folded', (e) => { e.returnValue = folded; });  // the overlay asks once, as it loads
ipcMain.on('airvibe:fold', (_e, /** @type {boolean} */ on) => { if (folded !== Boolean(on)) { folded = Boolean(on); saveOverlay(); } });
ipcMain.handle('airvibe:attention', () => { if (overlay && !overlay.isVisible()) overlay.showInactive(); });  // never takes the focus
ipcMain.handle('airvibe:click-through', (_e, on) => setClickThrough(Boolean(on)));
ipcMain.handle('airvibe:click-through-handle', () => { ct.handle(); applyClickThrough(); });  // the dot on the bar
// a text field of the overlay was clicked: opened by the dot during a game, the overlay takes the focus only now
ipcMain.handle('airvibe:want-focus', () => {
  if (!ct.peeking() || !ct.type() || !overlay || overlay.isDestroyed()) return;
  applyClickThrough();
  overlay.focus();
});
ipcMain.handle('airvibe:hide', () => overlay && overlay.hide());
// Clicks on the transparent parts of the overlay window go to the app behind it. The window ignores the
// mouse except while the pointer is over the visible panel; the renderer reports the panel's rectangle and
// the main process checks the pointer itself (forwarded mouse moves are not delivered reliably on Windows).
// With click-through on, the only such place is the dot on the bar (the renderer reports its rectangle too).
/** @type {AirVibePanelRect | null} */
let panelRect = null;  // in window coordinates; `handle`: the dot's rectangle while it shows
let mouseTaken = null;
ipcMain.on('airvibe:panel-rect', (_e, /** @type {AirVibePanelRect} */ r) => { panelRect = r; });
function updateMouse() {
  if (!overlay || overlay.isDestroyed() || !overlay.isVisible()) return;
  const p = screen.getCursorScreenPoint();
  const b = overlay.getContentBounds();
  const x = p.x - b.x; const y = p.y - b.y;
  const inside = (r) => Boolean(r) && x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h;
  // opened by the dot during a game: once the pointer has been off the panel for a while, clicks pass again
  if (ct.pointer(inside(panelRect) || overlay.isFocused())) applyClickThrough();
  const take = gripHeld() || inside(state.clickThrough ? panelRect && panelRect.handle : panelRect);
  if (take !== mouseTaken) {
    mouseTaken = take;
    overlay.setIgnoreMouseEvents(!take, { forward: true });
    if (process.env.AIRVIBE_DEBUG_MOUSE) log('overlay takes the mouse:', take);
  }
}
setInterval(updateMouse, 80);

ipcMain.handle('airvibe:resize', (_e, /** @type {number} */ h) => {
  if (!overlay) return;
  if (process.env.AIRVIBE_DEBUG_MOUSE) log('resize to', h);
  const b = overlay.getBounds();
  const height = Math.max(60, Math.min(clampSize(sizes[modeKey()]).h, Math.round(h)));  // content, up to the user's size
  if (height !== b.height) overlay.setBounds({ ...b, height });
  if (process.env.AIRVIBE_DEBUG_MOUSE) log('window height now', overlay.getBounds().height);
});

// While the corner grip is held the overlay keeps the mouse, also with the pointer past the panel's edge (it is
// ahead of the window while dragging out): otherwise the window goes click-through under it and the release goes
// to the app behind. Not for long without a move: a renderer that never says sizeDone cannot leave it stuck.
let gripAt = 0;
const gripHeld = () => Date.now() - gripAt < 10000;
ipcMain.on('airvibe:size-start', () => { gripAt = Date.now(); updateMouse(); });
ipcMain.on('airvibe:set-size', (_e, /** @type {AirVibeSize} */ s) => {  // dragging the corner grip
  if (!overlay || !s) return;
  if (gripAt) gripAt = Date.now();
  sizes[modeKey()] = clampSize(s);
  const b = overlay.getBounds();
  overlay.setBounds({ ...b, width: sizes[modeKey()].w, height: sizes[modeKey()].h });
  send('overlay-size', sizes[modeKey()]);
});
ipcMain.on('airvibe:size-done', () => {
  gripAt = 0; updateMouse();
  saveOverlay();
});
ipcMain.handle('airvibe:get-size', () => clampSize(sizes[modeKey()]));

// ---- the installed app's engine runtime (app/src/setup/runtime.js) ----------------------------------------
// the engine's source and uv ship in the app's resources; in a clone, the repository's engine and uv from PATH
const RUNTIME = {
  engineDir: app.isPackaged ? path.join(process.resourcesPath, 'engine') : path.join(ROOT, 'engine'),
  uv: app.isPackaged ? path.join(process.resourcesPath, 'uv', process.platform === 'win32' ? 'uv.exe' : 'uv') : 'uv',
  version: app.getVersion(),
};
// the runtime steps running now (uv, airvibe setup): stopped when the app quits, so a closed setup window leaves none
const stepsRunning = new Set();
// one process of a runtime step: lines of its output as they come, stdout's text at the end
function runStep(exe, args, { env, cwd, line }) {
  return new Promise((resolve) => {
    let out = '';
    // each stream as lines, UTF-8 or else the system's code page (uv's Windows errors: runtime.lineDecoder)
    const dec = [runtime.lineDecoder(), runtime.lineDecoder()];
    const take = (i, lines) => { for (const l of lines) { if (i === 0) out += l + '\n'; if (l.trim()) line(l); } };
    let p;
    try { p = spawn(exe, args, { env, cwd, windowsHide: true }); } catch (e) { line(String(e)); resolve({ code: 1, out }); return; }
    stepsRunning.add(p);
    p.stdout.on('data', (d) => take(0, dec[0].push(d)));
    p.stderr.on('data', (d) => take(1, dec[1].push(d)));
    p.on('error', (e) => { line(String(e)); resolve({ code: 1, out }); });
    p.on('close', (code) => { stepsRunning.delete(p); take(0, dec[0].end()); take(1, dec[1].end()); resolve({ code: code === null ? 1 : code, out }); });
  });
}
// `AirVibe.exe --setup=headless [--languages=zh,en --engine=auto --keys=auto --agent=auto --china --no-model]`:
// the first-launch setup without a window (the silent installer's /SETUP); the summary goes to
// <data>/install-result.json and the exit code is install.ps1's
const HEADLESS = process.argv.includes('--setup=headless');
async function headlessSetup() {
  const o = { ...runtime.parseFlags(process.argv), ...RUNTIME, dataDir: DATA_DIR, launcher: app.isPackaged ? process.execPath : '' };
  const logFile = path.join(DATA_DIR, 'setup.log');
  fs.mkdirSync(DATA_DIR, { recursive: true });
  runtime.startLog(logFile);
  const out = fs.createWriteStream(logFile, { flags: 'a' });
  const hooks = { line: (t) => out.write(t + '\n'), step: (id, st, d) => out.write(`== ${id} ${st}${d ? ': ' + d : ''}\n`) };
  let code = 1;
  try {
    const res = await runtime.setup(o, runStep, hooks);
    code = (await runtime.report(o, res, runStep, hooks)).code;
  } catch (e) { out.write(String((e && e.stack) || e) + '\n'); }
  out.end(() => app.exit(code));
}
// an installed app whose runtime another version set up: its packages again (seconds, from uv's cache)
async function refreshRuntime() {
  if (!app.isPackaged || process.env.AIRVIBE_ENGINE) return;
  if (runtime.state(DATA_DIR, RUNTIME) !== 'update') return;
  log('engine runtime from another version: updating its packages');
  const res = await runtime.setup({ ...RUNTIME, dataDir: DATA_DIR, update: true }, runStep, { line: (t) => log('setup:', t) });
  if (res.code !== 0) log('runtime update failed:', res.error || res.code);
}

// the first-launch setup window (app/src/setup/window.js): an installed app without its engine runtime, or
// AIRVIBE_SETUP=1 (a clone: the repository's engine and uv from PATH, into AIRVIBE_DATA); AIRVIBE_SETUP_FAKE=1 downloads
// nothing; AIRVIBE_SETUP_SHOTS=<folder> writes every page in zh, ja and en as PNG, off-screen, and quits
function setupWindow() {
  const shots = process.env.AIRVIBE_SETUP_SHOTS || '';
  return require('./setup/window').makeSetup({
    electron: require('electron'), runtime, runStep, systemLocale: SYSTEM_LOCALE, shots,
    base: { ...RUNTIME, dataDir: DATA_DIR, launcher: app.isPackaged ? process.execPath : '' },
    fake: shots || process.env.AIRVIBE_SETUP_FAKE === '1' ? require('./setup/fake') : null,
    log: (t) => log('setup:', t), isAutostart: () => startsWithWindows(), appDir: APP_DIR,
  });
}
const needsSetup = () => process.env.AIRVIBE_SETUP === '1' ||
  (app.isPackaged && !process.env.AIRVIBE_ENGINE && runtime.state(DATA_DIR, RUNTIME) === 'missing');

app.whenReady().then(async () => {
  if (mac) Object.assign(process.env, await mac.terminalEnv());  // before the setup and the engine look for the agents
  if (HEADLESS) { headlessSetup(); return; }
  SYSTEM_LOCALE = (app.getPreferredSystemLanguages && app.getPreferredSystemLanguages()[0]) || app.getLocale() || '';
  trayText.system(SYSTEM_LOCALE);  // the UI language until the engine's settings are read
  if (process.env.AIRVIBE_SETUP_SHOTS) {
    const files = await setupWindow().shots(process.env.AIRVIBE_SETUP_SHOTS);
    log('setup screenshots:', files.length);
    app.exit(0);
    return;
  }
  let setupChoice = null;
  if (needsSetup()) {
    setupChoice = await setupWindow().open();
    if (!setupChoice) { app.quit(); return; }  // closed before the end: the next start opens it again
    ENGINE_EXE = engineExe();
  } else await refreshRuntime();
  try { if (loginItem.migrate()) log('start with Windows: entry moved to its own name', LOGIN_NAME); } catch (e) { log('login item:', e); }
  startEngine();
  createOverlay();
  buildTray();
  if (setupChoice && setupChoice.autostart !== startsWithWindows()) setStartWithWindows(setupChoice.autostart);
  const up = await waitForEngine();
  readToken();
  send('engine', { up, port: PORT, token });
  try { const v = await api('GET', '/vibe/settings'); state.vibeMode = v.permission_mode; buildTray(); } catch { /* engine without vibe */ }
  if (up) { api('POST', '/vibe/active', { on: state.vibe }).catch(() => {}); loadVerbatim(); }
  if (process.env.AIRVIBE_OPEN_SETTINGS === '1') openSettings();
  if (process.env.AIRVIBE_OPEN_CONSOLE === '1') openConsole('vibe');
  if (process.env.AIRVIBE_START_WITH_WINDOWS === '1' || process.env.AIRVIBE_START_WITH_WINDOWS === '0') {
    setStartWithWindows(process.env.AIRVIBE_START_WITH_WINDOWS === '1');  // same as the tray checkbox
  }
  for (const [accel, fn] of Object.entries(HOTKEYS)) {
    if (!globalShortcut.register(accel, fn)) {
      log('hotkey taken:', accel);
      hotkeysTaken.push(accel);  // shown on the overlay: a dead key is otherwise invisible
    }
  }
  if (hotkeysTaken.length) send('error', `hotkey taken by another app: ${hotkeysTaken.join(', ')}`);
  await loadKeys();  // the keys the settings window changes
  await loadSettings();  // the tray's language, click-through kept from the last run
  if (mac) startMacKeys();  // macOS: the keys to hold go through the app (Accessibility)
  // CI (AIRVIBE_SMOKE=<file>): the app started, the engine answered, the overlay exists; written once, then quit
  if (process.env.AIRVIBE_SMOKE) {
    fs.writeFileSync(process.env.AIRVIBE_SMOKE, JSON.stringify({ engineUp: up, overlay: Boolean(overlay && !overlay.isDestroyed()),
      platform: process.platform, packaged: app.isPackaged, lang: trayText.lang(), engine: ENGINE_EXE }));
    setTimeout(() => app.quit(), 500);
  }
});

// ---- macOS: the keys to hold and typing into other apps need the Accessibility permission ----------------
const mac = process.platform === 'darwin' ? require('./mac') : null;
let macHook = null;  // the uiohook instance once the key hook runs
let macAsked = false;  // the notice is shown once per run
function macTrusted() { return Boolean(mac) && systemPreferences.isTrustedAccessibilityClient(false); }  // never prompts
function startMacKeys() {
  if (!mac || macHook || process.env.AIRVIBE_NO_KEYHOOK === '1') return;
  if (!macTrusted()) { askAccessibility(); return; }
  try {
    const { uIOhook } = require('uiohook-napi');
    mac.startKeys(uIOhook, (name, down) => { api('POST', '/keys', { name, down }).catch(() => {}); });
    macHook = uIOhook;
    log('key hook on (Accessibility allowed)');
  } catch (e) { log('no key hook:', e.message || e); }
}
// a clear notice with a button that opens the right page of System Settings; the app waits for the switch
async function askAccessibility() {
  if (macAsked) return;
  macAsked = true;
  const t = trayText.t;
  /** @type {import('electron').MessageBoxOptions} */
  const box = { type: 'info', title: t('mac.accessTitle'), message: t('mac.accessTitle'),
    detail: t('mac.accessBody'), buttons: [t('mac.accessOpen'), t('mac.accessLater')], defaultId: 0, cancelId: 1 };
  // on the overlay: without a window macOS runs the notice modally, and the whole app stands still until it is answered
  const r = await (overlay && !overlay.isDestroyed() ? dialog.showMessageBox(overlay, box) : dialog.showMessageBox(box));
  if (r.response === 0) shell.openExternal(mac.ACCESSIBILITY_URL);
  const wait = setInterval(() => { if (macTrusted()) { clearInterval(wait); startMacKeys(); } }, 2000);
}
// the engine's dictation and "type: ..." on macOS: pasted here; without the permission the text waits on the
// clipboard and the overlay says so
ipcMain.handle('airvibe:type-text', async (_e, /** @type {string} */ text) => {
  if (!mac || typeof text !== 'string' || !text) return false;
  if (!macTrusted() || !macHook) {
    if (text !== '\n') clipboard.writeText(text);
    send('notice', trayText.t('mac.pasteFallback'));
    askAccessibility();
    return false;
  }
  return mac.pasteText({ clipboard, hook: macHook, sleep: (ms) => new Promise((r) => setTimeout(r, ms)) }, text);
});

app.on('window-all-closed', (e) => e.preventDefault()); // keep running in the tray
app.on('will-quit', () => {
  quitting = true;
  globalShortcut.unregisterAll();
  if (macHook) { try { macHook.stop(); } catch { /* already stopped */ } }
  if (engine) engine.kill();
  for (const p of stepsRunning) { try { p.kill(); } catch { /* already gone */ } }
});
