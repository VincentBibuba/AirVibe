// One string table for the app: app/src/i18n/<lang>.json, flat keys ("tray.quit", "overlay.vibe.idle",
// "settings.key.<setting>", "settings.key.<setting>.hint"). zh (简体),
// zh-Hant (繁體), ja and en, with the same keys in all four (engine/tests/test_i18n_tables.py). A key missing in
// zh-Hant reads zh, one missing anywhere reads English, then the key itself. "{name}" in a string is filled from
// `vars` by t(); a value may also be a list (the console's key table).
// The same file works in the main process (require: the tables are read from the .json files) and in a window
// (<script src="../i18n/i18n.js">: window.kanpeI18n; the main process hands the window its language and the
// tables when it loads, window.kanpe.i18n, so a window's first line can already use them).
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make(true);
  else root.kanpeI18n = make(false);
})(/** @type {any} */ (typeof self !== 'undefined' ? self : this), (node) => {
  'use strict';
  const LANGS = ['zh', 'zh-Hant', 'ja', 'en'];

  // a system locale ("zh-CN", "zh-TW", "zh-Hant-HK", "ja-JP", "en-US") as one of LANGS; "" for any other language
  function fromLocale(locale) {
    const l = String(locale || '').replace('_', '-');
    if (/^zh(-Hant|-TW|-HK|-MO)/i.test(l)) return 'zh-Hant';
    if (/^zh/i.test(l)) return 'zh';
    if (/^ja/i.test(l)) return 'ja';
    if (/^en/i.test(l)) return 'en';
    return '';
  }

  // The UI language: 「界面和提示的语言」 (the setting ui_lang) when the user set it to one of LANGS; else the
  // system's language when it is Chinese, Japanese or English; else English. `opts.explicit` lists the settings the
  // user set (GET /settings answers it; without it a ui_lang in LANGS counts), `opts.system` is the system locale.
  function uiLang(values, opts) {
    const v = values || {};
    const o = opts || {};
    const set = !Array.isArray(o.explicit) || o.explicit.includes('ui_lang');
    if (set && LANGS.includes(v.ui_lang)) return v.ui_lang;
    return fromLocale(o.system) || 'en';
  }

  // On a Mac the app's shortcuts are Command and Option (Electron's CommandOrControl+Alt): the tables write them as
  // on Windows, Ctrl+Alt+O, and a Mac reads Cmd+Option+O
  function macKeys(s) {
    if (Array.isArray(s)) return s.map(macKeys);
    return typeof s === 'string' ? s.replace(/Ctrl\+Alt\+/g, 'Cmd+Option+').replace(/\bCtrl\+/g, 'Cmd+') : s;
  }

  // t(key, vars) in `lang` over `tables` ({ zh: {...}, en: {...}, ... }); t.lang is the language used;
  // opts.mac: shortcuts as a Mac writes them
  function makeT(tables, lang, opts) {
    const mac = Boolean(opts && opts.mac);
    const all = tables || {};
    lang = LANGS.includes(lang) ? lang : 'en';
    const chain = [all[lang], lang === 'zh-Hant' ? all.zh : null, all.en].filter(Boolean);
    const t = (key, vars) => {
      let s = key;
      for (const table of chain) if (Object.prototype.hasOwnProperty.call(table, key)) { s = table[key]; break; }
      if (vars && typeof s === 'string') s = s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
      return mac ? macKeys(s) : s;
    };
    t.has = (key) => chain.some((table) => Object.prototype.hasOwnProperty.call(table, key));
    t.lang = lang;
    t.keys = () => [...new Set(chain.flatMap((table) => Object.keys(table)))];
    return t;
  }

  // The keys under `prefix` as an object, the way the windows used their own dicts: d.idle is t('overlay.idle'),
  // d.vibe.asking is t('overlay.vibe.asking'); a key that is not there reads undefined. Strings come raw ("{n}"
  // is replaced by the caller), so code written for the old dicts works unchanged.
  /** @returns {Record<string, any>} */
  function dict(t, prefix) {
    const kids = new Map();  // every prefix -> the next parts under it, built once
    for (const k of t.keys()) {
      const parts = k.split('.');
      for (let i = 1; i < parts.length; i++) {
        const p = parts.slice(0, i).join('.');
        if (!kids.has(p)) kids.set(p, new Set());
        kids.get(p).add(parts[i]);
      }
    }
    const under = (p) => [...(kids.get(p) || [])];
    const make = (p) => new Proxy({}, {
      get(_o, name) {
        if (typeof name !== 'string') return undefined;
        const full = `${p}.${name}`;
        if (t.has(full)) return t(full);
        return under(full).length ? make(full) : undefined;
      },
      has: (_o, name) => typeof name === 'string' && (t.has(`${p}.${name}`) || under(`${p}.${name}`).length > 0),
      ownKeys: () => [...new Set(under(p))],
      getOwnPropertyDescriptor: (o, name) => (typeof name === 'string' && (t.has(`${p}.${name}`) || under(`${p}.${name}`).length)
        ? { enumerable: true, configurable: true, value: o[name] } : undefined),
    });
    return make(prefix);
  }

  // in a window: the language and the tables the main process handed over (window.kanpe.i18n), else the
  // browser's language and no tables (keys show; only in tests that load a page without the app)
  function forWindow(w) {
    const g = w || (typeof window !== 'undefined' ? window : {});
    const boot = (g.kanpe && g.kanpe.i18n && typeof g.kanpe.i18n === 'object') ? g.kanpe.i18n : {};
    const lang = boot.lang || fromLocale(g.navigator && g.navigator.language) || 'en';
    const t = makeT(boot.tables || {}, lang, { mac: boot.platform === 'darwin' });
    return { t, lang: t.lang, system: boot.system || (g.navigator && g.navigator.language) || '', dict: (p) => dict(t, p) };
  }

  // the main process: every table, read from the .json files next to this one
  function tables() {
    const optional = (file) => { try { return require(file); } catch { return {}; } };  // the public build has none
    return Object.fromEntries(LANGS.map((l) => [l, { ...require(`./${l}.json`), ...optional(`./${l}.private.json`) }]));
  }

  const api = { LANGS, fromLocale, uiLang, makeT, macKeys, dict, forWindow };
  return /** @type {typeof api & { tables?: typeof tables }} */ (node ? { ...api, tables } : api);
});
