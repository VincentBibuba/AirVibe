// Checks the app's plain JavaScript for names that are used but never defined, or defined and never used
// (CI: npx eslint@10.14.0 app/src). No build step, no framework: the overlay, console and settings windows are
// browser scripts; main.js, preload.js, childenv.js, tray.js and setup/'s window, runtime, preload and fake run in
// Electron's Node; i18n.js runs in both.
const browser = {
  window: 'readonly', document: 'readonly', navigator: 'readonly', fetch: 'readonly', WebSocket: 'readonly',
  setTimeout: 'readonly', clearTimeout: 'readonly', setInterval: 'readonly', clearInterval: 'readonly',
  requestAnimationFrame: 'readonly', cancelAnimationFrame: 'readonly', ResizeObserver: 'readonly', getComputedStyle: 'readonly', console: 'readonly',
  Date: 'readonly', Map: 'readonly', Set: 'readonly', Promise: 'readonly', URL: 'readonly', Node: 'readonly',
  AirVibeBoard: 'readonly', AirVibeFold: 'readonly', module: 'readonly', performance: 'readonly', self: 'readonly', globalThis: 'readonly',
  Event: 'readonly', AudioContext: 'readonly', HTMLInputElement: 'readonly', MutationObserver: 'readonly',
};
const node = {
  require: 'readonly', process: 'readonly', __dirname: 'readonly', console: 'readonly', module: 'readonly',
  setTimeout: 'readonly', clearTimeout: 'readonly', setInterval: 'readonly', clearInterval: 'readonly', fetch: 'readonly',
  Buffer: 'readonly', AbortSignal: 'readonly', TextDecoder: 'readonly',
};
const rules = {
  'no-undef': 'error',
  'no-unused-vars': ['error', { args: 'none', caughtErrors: 'none', destructuredArrayIgnorePattern: '.' }],
};

const nodeFiles = ['app/src/main.js', 'app/src/preload.js', 'app/src/childenv.js', 'app/src/tray.js', 'app/src/mac.js',
  // the first-launch setup window's main-process side, its preload and its fake engine for tests
  'app/src/setup/window.js', 'app/src/setup/runtime.js', 'app/src/setup/preload.js', 'app/src/setup/fake.js'];

export default [
  { files: nodeFiles, languageOptions: { sourceType: 'commonjs', globals: node }, rules },
  { files: ['app/src/**/*.js'], ignores: nodeFiles,
    languageOptions: { sourceType: 'script', globals: browser }, rules },
  // the string tables: the windows load it as a script, the main process requires it
  { files: ['app/src/i18n/i18n.js'], languageOptions: { globals: { ...browser, require: 'readonly' } }, rules },
];
