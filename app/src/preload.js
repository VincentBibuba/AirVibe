const { contextBridge, ipcRenderer } = require('electron');

const CHANNELS = ['engine', 'state', 'error', 'vibe-toggle', 'resumed', 'overlay-size', 'console-tab', 'overlay-look', 'notice'];

// what a window may ask of the main process; its type (app/src/types.d.ts) is what the windows are checked against
/** @type {AirVibeApi} */
const api = {
  // the UI language and the string tables (app/src/i18n), there before the window's own script runs
  i18n: ipcRenderer.sendSync('airvibe:i18n'),
  config: () => ipcRenderer.invoke('airvibe:config'),
  attention: () => ipcRenderer.invoke('airvibe:attention'),
  panelRect: (r) => ipcRenderer.send('airvibe:panel-rect', r),
  sizeStart: () => ipcRenderer.send('airvibe:size-start'),  // the corner grip is pressed: keep the mouse until sizeDone
  setSize: (s) => ipcRenderer.send('airvibe:set-size', s),
  sizeDone: () => ipcRenderer.send('airvibe:size-done'),
  getSize: () => ipcRenderer.invoke('airvibe:get-size'),
  openPath: (p) => ipcRenderer.invoke('airvibe:open-path', p),
  clickThrough: (on) => ipcRenderer.invoke('airvibe:click-through', on),
  clickThroughHandle: () => ipcRenderer.invoke('airvibe:click-through-handle'),  // the dot on the bar: the overlay takes clicks again
  wantFocus: () => ipcRenderer.invoke('airvibe:want-focus'),  // a text field was clicked while the dot has the overlay open
  hide: () => ipcRenderer.invoke('airvibe:hide'),
  resize: (h) => ipcRenderer.invoke('airvibe:resize', h),
  vibeSend: (text) => ipcRenderer.invoke('airvibe:vibe-send', text),
  typeText: (text) => ipcRenderer.invoke('airvibe:type-text', text),  // macOS: the app pastes what the engine typed
  vibeListen: () => ipcRenderer.invoke('airvibe:vibe-listen'),
  vibeAlways: (on) => ipcRenderer.invoke('airvibe:vibe-always', on),
  folded: ipcRenderer.sendSync('airvibe:folded'),  // Vibe was folded by hand when the app last ran: it starts folded
  fold: (on) => ipcRenderer.send('airvibe:fold', on),  // folded by hand (true) or unfolded (false): the app keeps it
  openConsole: () => ipcRenderer.invoke('airvibe:open-console'),
  openSettings: () => ipcRenderer.invoke('airvibe:open-settings'),  // the overlay's ⚙ button
  shot: () => ipcRenderer.invoke('airvibe:shot'),  // the overlay's 📷 button: a screenshot without AirVibe's own windows
  setPrivacy: (on) => ipcRenderer.invoke('airvibe:privacy', on),  // the settings window: hidden from screen sharing
  setStartWithWindows: (on) => ipcRenderer.invoke('airvibe:start-with-windows', on),
  overlayLook: (look) => ipcRenderer.send('airvibe:overlay-look', look),  // a look slider is moving: the overlay previews it
  strings: () => ipcRenderer.invoke('airvibe:strings'),  // the string table, every language (app/src/i18n)
  settingsChanged: (keys) => ipcRenderer.send('airvibe:settings-changed', keys),  // saved: the tray's language follows
  hotkeys: (keys) => ipcRenderer.invoke('airvibe:hotkeys', keys),  // [hotkeys] changed: register them; answers the ones taken
  vibeModeState: (mode) => ipcRenderer.send('airvibe:vibe-mode-state', mode),  // the permission mode changed: the tray follows
  regionDone: (r) => ipcRenderer.invoke('airvibe:region-done', r),
  verbatimState: (on) => ipcRenderer.send('airvibe:verbatim-state', on),  // the "原样输入" switch changed: the tray follows
  announceState: (on) => ipcRenderer.send('airvibe:announce-state', on),  // the "播报" switch changed: the tray follows
  on: (channel, fn) => {
    if (CHANNELS.includes(channel)) ipcRenderer.on(channel, (_e, v) => fn(v));
  },
};
contextBridge.exposeInMainWorld('airvibe', api);
