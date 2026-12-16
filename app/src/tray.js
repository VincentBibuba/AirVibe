// The tray's menu, in the UI language: a template for Electron's Menu.buildFromTemplate, built from the app's
// state and the string table (app/src/i18n). No Electron in here: main.js builds the menu from it, the app's tests
// read it under node. `trayText` keeps the language: main.js rebuilds the menu when a setting changes it.
'use strict';
const { makeT, tables, uiLang } = require('./i18n/i18n');

const shown = (accel) => String(accel || '').replace('CommandOrControl', 'Ctrl');  // in the labels
const PERMISSION_MODES = ['auto', 'acceptEdits', 'manual', 'plan'];

// the language the tray (and every window) speaks now: the system's until the engine's settings are read;
// set(values, opts) takes them (opts: { explicit, system }, see i18n.uiLang) and says whether it changed
function makeTrayText(strings = tables(), system = '', platform = process.platform) {
  const opts = { mac: platform === 'darwin' };  // shortcuts as a Mac writes them
  let t = makeT(strings, uiLang({}, { explicit: [], system }), opts);
  let last = { values: {}, opts: { explicit: [] } };
  const pick = () => {
    const lang = uiLang(last.values, { system, ...last.opts });
    if (lang === t.lang) return false;
    t = makeT(strings, lang, opts);
    return true;
  };
  return {
    t: (key, vars) => t(key, vars),
    lang: () => t.lang,
    set(values, opts) { last = { values: values || {}, opts: opts || {} }; return pick(); },
    system(locale) { system = locale || ''; return pick(); },  // known once the app is ready
  };
}

// s: the app's state; keys: { help, shot, ... } accelerators now ('' = none); startWithWindows; act: what each
// item does (functions); t: the strings
/** @param {AirVibeState} s @param {(key: string) => string} t */
function trayTooltip(s, t) {
  return t('tray.tooltip');
}

/**
 * @param {{ s: AirVibeState, keys: Record<string, string>, startWithWindows: boolean,
 *   act: Record<string, (...args: any[]) => unknown>, t: (key: string, vars?: object) => string }} o
 * @returns {import('electron').MenuItemConstructorOptions[]} Electron's own type: a typo in `type` or a field fails tsc
 */
function trayTemplate({ s, keys, startWithWindows, act, t }) {
  const why = s.clickThroughWhy === 'app' ? t('tray.clickThroughApp') : '';  // only the user's programs
  return [
    { label: t('tray.vibeTalk', { key: 'Ctrl+Alt+Space' }), click: act.talk },
    { label: t('tray.vibeAlways', { key: 'Ctrl+Alt+Shift+Space' }), type: 'checkbox', checked: s.vibeAlways, click: (i) => act.vibeAlways(i.checked) },
    { label: t('tray.vibeMode'), submenu: PERMISSION_MODES.map((m) => (
      { label: t(`tray.vibeMode.${m}`), type: 'radio', checked: s.vibeMode === m, click: () => act.vibeMode(m) })) },
    { label: t('tray.announce'), type: 'checkbox', checked: s.announce, click: (i) => act.announce(i.checked) },
    // quiet hours: sound on until the night's quiet window ends; shown inside one
    { label: t('tray.quietOverride'), type: 'checkbox', visible: Boolean(s.quiet && s.quiet.show), checked: Boolean(s.quiet && s.quiet.override),
      click: (i) => act.quietOverride(i.checked) },
    { label: t('tray.vibeReset'), click: act.vibeReset },
    { type: 'separator' },
    { label: t('tray.verbatim'), type: 'checkbox', checked: s.verbatim, click: (i) => act.verbatim(i.checked) },
    { type: 'separator' },
    { label: t('tray.overlay', { key: 'Ctrl+Alt+H' }), click: act.overlay },
    { label: t('tray.clickThrough', { key: 'Ctrl+Alt+M' }) + why, type: 'checkbox', checked: s.clickThrough, click: (i) => act.clickThrough(i.checked) },
    { label: t('tray.privacy'), type: 'checkbox', checked: s.privacy, click: (i) => act.privacy(i.checked) },
    { type: 'separator' },
    { label: t('tray.console', { key: 'Ctrl+Alt+O' }), click: act.console },
    { label: keys.shot ? t('tray.shotKey', { key: shown(keys.shot) }) : t('tray.shot'), click: act.shot },
    { label: t('tray.region', { key: 'Ctrl+Alt+S' }), click: act.region },
    { label: t('tray.settings'), click: act.settings },
    { label: t('tray.startWithWindows'), type: 'checkbox', checked: startWithWindows, click: (i) => act.startWithWindows(i.checked) },
    { label: t('tray.quit'), click: act.quit },
  ];
}

module.exports = { makeTrayText, trayTemplate, trayTooltip, shown };
