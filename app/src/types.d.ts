// The types the main process, preload.js and the windows share (tsc checkJs: npx tsc -p app). Nothing here
// runs: the windows are plain scripts, and this file only tells the checker what crosses between them, the IPC
// API preload.js puts on window.kanpe, what the main process sends on each channel, the engine's settings rows
// (GET /settings) and the scripts a window loads before its own (window.KanpeBoard and the others).

/** The app's state the main process keeps and sends on 'state' (the tray, the overlay and the settings window show it). */
interface KanpeState {
  vibe: boolean;
  announce: boolean;
  vibeAlways: boolean;
  vibeMode: string;
  verbatim: boolean;
  clickThrough: boolean;
  /** why click-through is on (app/src/clickthrough.js), null while off */
  clickThroughWhy: 'manual' | 'app' | 'game' | null;
  clickThroughAuto: boolean;
  privacy: boolean;
  /** quiet hours: the tray item shows inside a quiet window; "sound on for now" until it ends */
  quiet?: { show: boolean; override: boolean };
}

/** kanpe.config(): the app's side of things. */
interface KanpeConfig {
  port: number;
  token: string;
  state: KanpeState;
  dataDir: string;
  startWithWindows: boolean;
  keysTaken: string[];
  hotkeys: { accel: string; id: string; taken: boolean }[];
  /** conversation mode now: the settings window adds it after asking the engine */
  talk?: boolean;
  /** quiet hours' "sound on for now", asked of the engine likewise */
  quietOverride?: boolean;
}

/** The overlay's size limit for the mode it is in (the corner grip). */
interface KanpeSize { w: number; h: number }

/** The overlay's look ([overlay] opacity and text_scale in %, the folded pill's mini_width / mini_height in px), previewed while a slider of the settings window moves. */
interface KanpeLook { opacity?: number; text_scale?: number; mini_width?: number; mini_height?: number }


/** What the main process sends on each channel preload.js lets through (kanpe.on). */
interface KanpeEvents {
  /** error: the engine's last error line when it stopped */
  engine: { up: boolean; port?: number; token?: string; error?: string };
  state: KanpeState;
  error: string;
  'vibe-toggle': boolean;
  'overlay-size': KanpeSize;
  'console-tab': string;
  'overlay-look': KanpeLook;
  /** a line for the overlay (macOS: pasted text waits on the clipboard) */
  notice: string;
}

/** The rectangle of the overlay's panel (window coordinates); `handle`: the dot on the bar while it shows. */
interface KanpePanelRect { x: number; y: number; w: number; h: number; handle?: KanpePanelRect | null }

/** A part of the screen dragged in the region window (its own coordinates, DIP). */
interface KanpeRegion { x: number; y: number; width: number; height: number }

/** The string tables and the language the main process hands a window before its script runs. */
interface KanpeI18nBoot {
  lang: string;
  system: string;
  platform: string;
  tables: Record<string, Record<string, string | string[]>>;
}

/** window.kanpe: everything a window asks of the main process (preload.js). */
interface KanpeApi {
  i18n: KanpeI18nBoot;
  config(): Promise<KanpeConfig>;
  attention(): Promise<void>;
  panelRect(r: KanpePanelRect): void;
  sizeStart(): void;
  setSize(s: KanpeSize): void;
  sizeDone(): void;
  getSize(): Promise<KanpeSize>;
  /** opens a file or folder inside the data folder; answers '' or why not */
  openPath(p: string): Promise<string>;
  clickThrough(on: boolean): Promise<void>;
  clickThroughHandle(): Promise<void>;
  wantFocus(): Promise<void>;
  hide(): Promise<void>;
  resize(h: number): Promise<void>;
  vibeSend(text: string): Promise<unknown>;
  /** macOS: the app pastes what the engine typed; false when it could not */
  typeText(text: string): Promise<boolean>;
  vibeListen(): Promise<unknown>;
  vibeAlways(on: boolean): Promise<void>;
  /** Vibe was folded by hand when the app last ran (overlay.json): the overlay starts folded */
  folded: boolean;
  fold(on: boolean): void;
  openConsole(): Promise<void>;
  openSettings(): Promise<void>;
  shot(): Promise<void>;
  setPrivacy(on: boolean): Promise<void>;
  setStartWithWindows(on: boolean): Promise<void>;
  overlayLook(look: KanpeLook): void;
  strings(): Promise<KanpeI18nBoot['tables']>;
  settingsChanged(keys: string[]): void;
  /** [hotkeys] changed: the app registers them and answers the ones another app has taken */
  hotkeys(keys: Record<string, string>): Promise<string[]>;
  vibeModeState(mode: string): void;
  regionDone(r: KanpeRegion | null): Promise<void>;
  verbatimState(on: boolean): void;
  announceState(on: boolean): void;
  on<K extends keyof KanpeEvents>(channel: K, fn: (payload: KanpeEvents[K]) => void): void;
}

/** One row of the settings window, from the engine's schema (kanpe/settings.py _i(); GET /settings). */
interface KanpeSettingItem {
  key: string;
  /** the kinds kanpe/settings.py's rows have: a comparison with any other word fails tsc */
  type: 'bool' | 'choice' | 'langs' | 'apps' | 'agents' | 'range' | 'number' | 'int' | 'list' | 'text' | 'key' | 'accel' | 'time';
  group: string;
  builds: 'both' | 'private';
  /** a state of the running app: switched through it, never saved by the engine */
  app?: boolean;
  restart?: boolean;
  choices?: (string | number)[];
  names?: Record<string, string>;
  support?: Record<string, string[]>;
  follows?: string;
  sub?: string;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
  preview?: boolean;
}

/** A row of the settings window that is a state of the running app: read from kanpe.config(), switched through the app. */
interface KanpeLiveSwitch {
  get(c: KanpeConfig): unknown;
  set(v: any): unknown;
}

/** GET /settings */
interface KanpeSettingsResponse {
  schema: KanpeSettingItem[];
  values: Record<string, unknown>;
  /** the keys the user set (the rest are defaults) */
  explicit: string[];
}

/** GET /settings/engine-advice: the speech engine for this computer, the reason, every engine's status here */
interface KanpeEngineAdvice {
  recommended: string;
  model: string;
  name: string;
  tier: 'gpu' | 'gpu-small' | 'cpu' | 'cpu-8gb' | 'unsupported';
  supported: boolean;
  configured: string;
  /** ``text``: one sentence in the UI language; ``code`` / ``params`` behind it */
  reason: { code: string; params: Record<string, unknown>; text: string; extra?: string };
  engines: {
    engine: string;
    model: string;
    name: string;
    status: 'recommended' | 'ok' | 'too_heavy' | 'not_installed';
    warn: { code: string; params: Record<string, unknown>; text: string } | null;
  }[];
}

/** the first-launch setup window's bridge (app/src/setup/preload.js) */
interface KanpeSetupApi {
  i18n: KanpeI18nBoot;
  plan(languages: string, lang: string, china: boolean): Promise<{ ok: boolean; plan?: any; error?: string; kind?: string }>;
  start(choices: { engine: string; languages: string; china: boolean; totalGb: number }): Promise<any>;
  retry(choices: { engine: string; languages: string; china: boolean; totalGb: number }): Promise<any>;
  progress(): Promise<any>;
  finish(choices: { keys: string; agent: string; workdir?: string }): Promise<any>;
  reachHf(): Promise<boolean>;
  reachPython(): Promise<boolean>;
  later(): Promise<void>;
  micAccess(): Promise<boolean>;
  macTrusted(): Promise<boolean>;
  openAccessibility(): Promise<void>;
  openLog(): Promise<string>;
  defaultWorkdir(): Promise<string>;
  pickFolder(current: string): Promise<string>;
  autostart(): Promise<boolean>;
  launch(choices: { autostart: boolean }): Promise<void>;
  onProgress(fn: (p: any) => void): void;
}

interface Window {
  kanpe: KanpeApi;
  kanpeInstall: KanpeSetupApi;
  /** the setup window's hooks for its screenshots (app/src/setup/window.js shots) */
  kanpeSetupTest?: { pages(): string[]; show(page: string, lang: string): Promise<void>; fakeMic(): void; state(): any };
  kanpeI18n: typeof import('./i18n/i18n.js');
  /** app/src/shared/kanpe-controls.js: a slider's filled part after its value was set in code */
  kanpeSyncRange?: (el: HTMLInputElement) => void;
  KanpeBoard: typeof import('./overlay/board.js');
  KanpeFold: typeof import('./overlay/fold.js');
  KanpeAsks: typeof import('./overlay/asks.js');
}

// the overlay's scripts loaded before overlay.js use these by their bare names
declare var KanpeBoard: Window['KanpeBoard'];
declare var KanpeFold: Window['KanpeFold'];
