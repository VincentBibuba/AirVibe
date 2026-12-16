// Start with Windows (the tray checkbox, off by default) under this app's own registry value name in
// HKCU\...\Run. Electron's default name is the AppUserModelId, "electron.app.Electron" for every Electron app run
// from a clone (electron.exe <app dir>), so two such apps wrote, and on "off" deleted, each other's entry. An entry
// left under that shared name is moved to the app's own name once, only when it starts this app (this electron.exe
// and, from a clone, this app folder). Electron joins the program and the arguments with spaces and quotes
// nothing, so a path with a space (a user folder whose name has a space) is quoted here, the way Windows splits a
// command line. No Electron here: main.js passes `app` in (tested with a stand-in).
'use strict';

const SHARED_NAME = 'electron.app.Electron';

// one argument as CommandLineToArgvW reads it back: quoted when it holds a space, tab or quote; backslashes doubled
// only before a quote
/** @param {string} a */
function quoteArg(a) {
  if (a !== '' && !/[\s"]/.test(a)) return a;
  return `"${a.replace(/(\\*)"/g, '$1$1\\"').replace(/(\\+)$/, '$1$1')}"`;
}

/** @param {string} p */
const same = (p, q) => typeof p === 'string' && typeof q === 'string' &&
  p.replace(/[\\/]+$/, '').replace(/\//g, '\\').toLowerCase() === q.replace(/[\\/]+$/, '').replace(/\//g, '\\').toLowerCase();

/**
 * @param {{ app: any, name: string, execPath: string, appPath: string, packaged: boolean, platform: string,
 *   args: () => string[] }} o args: the app's own arguments (--airvibe-data=..., --airvibe-port=...), read when written
 */
function makeLoginItem({ app, name, execPath, appPath, packaged, platform, args }) {
  const command = () => [...(packaged ? [] : [appPath]), ...args()];  // from a clone: electron.exe <app dir> ...
  const items = () => {
    try { return app.getLoginItemSettings({ path: execPath, args: command() }).launchItems || []; } catch { return []; }
  };
  // the entry starts this app: its program, and from a clone its first argument is this app folder
  const ours = (item) => same(item.path, execPath) && (packaged || same((item.args || [])[0], appPath));
  return {
    isOn() {
      if (platform !== 'win32') {
        try { return app.getLoginItemSettings({ path: execPath, args: command() }).openAtLogin; } catch { return false; }
      }
      return items().some((i) => i.name === name && i.enabled !== false);
    },
    set(on) {
      const win = platform === 'win32';
      app.setLoginItemSettings({ name, path: win ? quoteArg(execPath) : execPath, args: win ? command().map(quoteArg) : command(),
        openAtLogin: Boolean(on) });
    },
    // once at start: an entry this app wrote under the shared name moves to the app's own name
    migrate() {
      if (platform !== 'win32') return false;
      const old = items().find((i) => i.name === SHARED_NAME && ours(i));
      if (!old) return false;
      app.setLoginItemSettings({ name: SHARED_NAME, path: execPath, args: old.args || [], openAtLogin: false });
      if (old.enabled !== false) this.set(true);
      return true;
    },
  };
}

module.exports = { makeLoginItem, quoteArg, SHARED_NAME };
