// What the setup window may ask of the main process (app/src/setup/window.js answers it, only for that window).
const { contextBridge, ipcRenderer } = require('electron');

/** @type {AirVibeSetupApi} */
const api = {
  i18n: ipcRenderer.sendSync('airvibe:i18n'),  // the system's language and the string tables, before the page's script runs
  plan: (languages, lang, china) => ipcRenderer.invoke('setup:plan', languages, lang, china),
  start: (choices) => ipcRenderer.invoke('setup:start', choices),
  retry: (choices) => ipcRenderer.invoke('setup:retry', choices),
  progress: () => ipcRenderer.invoke('setup:progress'),
  finish: (choices) => ipcRenderer.invoke('setup:finish', choices),
  reachHf: () => ipcRenderer.invoke('setup:reach-hf'),
  reachPython: () => ipcRenderer.invoke('setup:reach-python'),
  later: () => ipcRenderer.invoke('setup:later'),
  micAccess: () => ipcRenderer.invoke('setup:mic-access'),
  macTrusted: () => ipcRenderer.invoke('setup:mac-trusted'),
  openAccessibility: () => ipcRenderer.invoke('setup:open-accessibility'),
  openLog: () => ipcRenderer.invoke('setup:open-log'),
  defaultWorkdir: () => ipcRenderer.invoke('setup:default-workdir'),
  pickFolder: (current) => ipcRenderer.invoke('setup:pick-folder', current),
  autostart: () => ipcRenderer.invoke('setup:autostart'),
  launch: (choices) => ipcRenderer.invoke('setup:launch', choices),
  onProgress: (fn) => { ipcRenderer.on('setup:progress', (_e, v) => fn(v)); },
};
contextBridge.exposeInMainWorld('airvibeInstall', api);
