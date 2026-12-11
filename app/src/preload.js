const { contextBridge, ipcRenderer } = require('electron');

const CHANNELS = ['engine', 'state', 'error', 'vibe-toggle', 'resumed', 'overlay-size', 'console-tab', 'overlay-look', 'notice'];

// what a window may ask of the main process; its type (app/src/types.d.ts) is what the windows are checked against
/** @type {KanpeApi} */
const api = {
  // the UI language and the string tables (app/src/i18n), there before the window's own script runs
  i18n: ipcRenderer.sendSync('kanpe:i18n'),
  config: () => ipcRenderer.invoke('kanpe:config'),
  attention: () => ipcRenderer.invoke('kanpe:attention'),
  panelRect: (r) => ipcRenderer.send('kanpe:panel-rect', r),
  sizeStart: () => ipcRenderer.send('kanpe:size-start'),  // the corner grip is pressed: keep the mouse until sizeDone
  setSize: (s) => ipcRenderer.send('kanpe:set-size', s),
  sizeDone: () => ipcRenderer.send('kanpe:size-done'),
  getSize: () => ipcRenderer.invoke('kanpe:get-size'),
  openPath: (p) => ipcRenderer.invoke('kanpe:open-path', p),
  clickThrough: (on) => ipcRenderer.invoke('kanpe:click-through', on),
  clickThroughHandle: () => ipcRenderer.invoke('kanpe:click-through-handle'),  // the dot on the bar: the overlay takes clicks again
  wantFocus: () => ipcRenderer.invoke('kanpe:want-focus'),  // a text field was clicked while the dot has the overlay open
  hide: () => ipcRenderer.invoke('kanpe:hide'),
  resize: (h) => ipcRenderer.invoke('kanpe:resize', h),
  vibeSend: (text) => ipcRenderer.invoke('kanpe:vibe-send', text),
  typeText: (text) => ipcRenderer.invoke('kanpe:type-text', text),  // macOS: the app pastes what the engine typed
  vibeListen: () => ipcRenderer.invoke('kanpe:vibe-listen'),
  vibeAlways: (on) => ipcRenderer.invoke('kanpe:vibe-always', on),
  folded: ipcRenderer.sendSync('kanpe:folded'),  // Vibe was folded by hand when the app last ran: it starts folded
  fold: (on) => ipcRenderer.send('kanpe:fold', on),  // folded by hand (true) or unfolded (false): the app keeps it
  openConsole: () => ipcRenderer.invoke('kanpe:open-console'),
  openSettings: () => ipcRenderer.invoke('kanpe:open-settings'),  // the overlay's ⚙ button
  shot: () => ipcRenderer.invoke('kanpe:shot'),  // the overlay's 📷 button: a screenshot without AirVibe's own windows
  setPrivacy: (on) => ipcRenderer.invoke('kanpe:privacy', on),  // the settings window: hidden from screen sharing
  setStartWithWindows: (on) => ipcRenderer.invoke('kanpe:start-with-windows', on),
  overlayLook: (look) => ipcRenderer.send('kanpe:overlay-look', look),  // a look slider is moving: the overlay previews it
  strings: () => ipcRenderer.invoke('kanpe:strings'),  // the string table, every language (app/src/i18n)
  settingsChanged: (keys) => ipcRenderer.send('kanpe:settings-changed', keys),  // saved: the tray's language follows
  hotkeys: (keys) => ipcRenderer.invoke('kanpe:hotkeys', keys),  // [hotkeys] changed: register them; answers the ones taken
  vibeModeState: (mode) => ipcRenderer.send('kanpe:vibe-mode-state', mode),  // the permission mode changed: the tray follows
  regionDone: (r) => ipcRenderer.invoke('kanpe:region-done', r),
  verbatimState: (on) => ipcRenderer.send('kanpe:verbatim-state', on),  // the "原样输入" switch changed: the tray follows
  announceState: (on) => ipcRenderer.send('kanpe:announce-state', on),  // the "播报" switch changed: the tray follows
  on: (channel, fn) => {
    if (CHANNELS.includes(channel)) ipcRenderer.on(channel, (_e, v) => fn(v));
  },
};
contextBridge.exposeInMainWorld('kanpe', api);
