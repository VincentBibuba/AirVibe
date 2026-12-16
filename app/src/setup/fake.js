// A made-up PC for the setup window's screenshots and tests (AIRVIBE_SETUP_FAKE=1): the plan airvibe.setup_plan would
// print for an ordinary laptop with a small NVIDIA GPU and a Chinese input method, and a process runner that only
// pretends (no download, nothing written outside the data folder it is given). Never used by a real install.
'use strict';

const fs = require('fs');
const path = require('path');

const ENGINES = [
  ['qwen3_asr_gpu', 'Qwen/Qwen3-ASR-1.7B', 'Qwen3-ASR-1.7B (GPU)', 'too_heavy', 4.7, 6.0, true,
    'heavy'],
  ['qwen3_asr_gpu', 'Qwen/Qwen3-ASR-0.6B', 'Qwen3-ASR-0.6B (GPU)', 'recommended', 1.9, 6.0, true, ''],
  ['funasr_nano_gpu', 'FunAudioLLM/Fun-ASR-Nano-2512', 'Fun-ASR-Nano (GPU)', 'ok', 2.0, 6.0, true, ''],
  ['funasr_nano', '', 'Fun-ASR-Nano (CPU)', 'ok', 1.0, 1.5, false, ''],
  ['sense_voice', '', 'SenseVoice-Small (CPU)', 'ok', 0.24, 1.5, false, ''],
];
const REASON = {
  zh: '这台电脑有 16 GB 内存和 RTX 4050 Laptop（6 GB 显存），你说 中文（简体） + English：所以用 Qwen3-ASR-0.6B (GPU)，中途换语言时也认得准。',
  'zh-Hant': '這台電腦有 16 GB 記憶體和 RTX 4050 Laptop（6 GB 顯示記憶體），你說 中文（简体） + English：所以用 Qwen3-ASR-0.6B (GPU)。',
  ja: 'この PC はメモリ 16 GB、RTX 4050 Laptop（VRAM 6 GB）で、話す言語は 中文（简体） + English: そのため Qwen3-ASR-0.6B (GPU) を使います。',
  en: 'This PC has 16 GB of memory and an RTX 4050 Laptop (6 GB): for 中文（简体） + English, Qwen3-ASR-0.6B (GPU) follows a switch of language best.',
};
const HEAVY = { zh: '需要 6.5 GB 显存，这台电脑有 6 GB', 'zh-Hant': '需要 6.5 GB 顯示記憶體，這台電腦有 6 GB',
  ja: 'VRAM が 6.5 GB 必要ですが、この PC は 6 GB です', en: 'needs 6.5 GB of GPU memory, this PC has 6 GB' };
const LANGS = [['zh', '中文（简体）'], ['zh-Hant', '中文（繁體）'], ['en', 'English'], ['ja', '日本語'], ['ko', '한국어'],
  ['es', 'Español'], ['fr', 'Français'], ['de', 'Deutsch'], ['pt', 'Português'], ['ru', 'Русский'], ['it', 'Italiano'],
  ['vi', 'Tiếng Việt']];

// AIRVIBE_SETUP_FAKE_FAIL=python: Python does not download unless the mainland China mirror is on (the failure page)
function plan(languages, lang, china) {
  if (process.env.AIRVIBE_SETUP_FAKE_FAIL === 'python' && !china) {
    throw Object.assign(new Error('uv venv failed (exit 2)'), { kind: 'python' });
  }
  return {
    machine: { os: 'windows', ram_gb: 15.7, cpu_threads: 16, gpu: { name: 'NVIDIA GeForce RTX 4050 Laptop GPU', vram_gb: 6.0 },
      drives: [{ drive: 'C:', free_gb: 41.2 }, { drive: 'D:', free_gb: 380.5 }] },
    ui_lang: lang, languages: (languages || 'zh,en').split(','),
    all_languages: LANGS.map(([code, name]) => ({ code, name })),
    recommended: 'qwen3_asr_gpu', model: 'Qwen/Qwen3-ASR-0.6B', name: 'Qwen3-ASR-0.6B (GPU)', tier: 'gpu-small', supported: true,
    reason: REASON[lang] || REASON.en,
    engines: ENGINES.map(([engine, model, name, status, modelGb, packagesGb, gpu, warn]) => ({
      engine, model, name, status, model_gb: modelGb, packages_gb: packagesGb, gpu,
      key: engine === 'qwen3_asr_gpu' ? `${engine}:${model}` : engine, warn: warn ? { text: HEAVY[lang] || HEAVY.en } : null })),
    keys: [
      { id: 'keyboard', talk: 'shift_r', dictate: 'ctrl_r', talk_name: 'Right Shift', dictate_name: 'Right Ctrl' },
      { id: 'mouse', talk: 'f14', dictate: 'ctrl_r', talk_name: 'F14', dictate_name: 'Right Ctrl' },
      { id: 'pause', talk: 'pause', dictate: 'ctrl_r', talk_name: 'Pause', dictate_name: 'Right Ctrl' },
      { id: 'one', talk: 'ctrl_r', dictate: '', talk_name: 'Right Ctrl', dictate_name: '' },
    ],
    keys_recommended: 'one', chinese_ime: true, japanese_ime: false, mac: false,
    agents: [
      { agent: 'claude', title: 'Claude Code', installed: true, supported: true, signed_in: true },
      { agent: 'codex', title: 'Codex CLI', installed: true, supported: true, signed_in: false },
      { agent: 't3code', title: 'T3 Code', installed: false, supported: true, signed_in: null },
      { agent: 'gemini', title: 'Gemini CLI', installed: false, supported: true, signed_in: null },
    ],
    agent_recommended: 'claude', china_hint: lang === 'zh',
  };
}

// pretends to run each step for `ms`; `uv venv` makes the venv's programs so the runtime's checks pass
function makeRun(ms = 400) {
  return async (exe, args, opts) => {
    await new Promise((r) => setTimeout(r, ms));
    if (args[0] === 'venv') {
      const bin = path.join(args[1], process.platform === 'win32' ? 'Scripts' : 'bin');
      const exeExt = process.platform === 'win32' ? '.exe' : '';
      fs.mkdirSync(bin, { recursive: true });
      for (const f of ['python', 'airvibe']) fs.writeFileSync(path.join(bin, f + exeExt), '');
    }
    if (args[1] === '--recommend') {
      return { code: 0, out: JSON.stringify({ engine: 'qwen3_asr_gpu', model: 'Qwen/Qwen3-ASR-0.6B', supported: true, torch: false,
        extra: 'cpu', agent: 'claude' }) + '\n' };
    }
    if (args[0] === '-m' && args[1] === 'airvibe.install_report') {
      return { code: 0, out: 'AIRVIBE_INSTALL_RESULT ' + JSON.stringify({ ok: true, code: 0, stage: 'done',
        selftest: { stt: { ok: true, heard: 1.0 } } }) + '\n' };
    }
    opts.line(`(fake) ${path.basename(exe)} ${args.join(' ')}`);
    return { code: 0, out: '' };
  };
}

module.exports = { plan, makeRun };
