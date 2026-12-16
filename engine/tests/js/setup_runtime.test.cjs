// The installed app's engine runtime (app/src/setup/runtime.js) with a fake process runner, in temp folders:
// the steps and their order, the CUDA path, failures and their exit codes, the update path, the summary and the data
// folder pointer. Run by tests/test_installer.py (node --test).
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const rt = require('../../../app/src/setup/runtime.js');

const CPU_REC = { engine: 'sense_voice', model: '', why: 'cpu', tier: 'cpu-8gb', supported: true, torch: false, extra: 'cpu',
  torch_index: '', agent: 'codex' };
const GPU_REC = { ...CPU_REC, engine: 'qwen3_asr_gpu', tier: 'gpu', torch: true, extra: 'qwen', torch_index: 'cu128', agent: 'claude' };

function fixture({ rec = CPU_REC, fail = null, platform = 'win32' } = {}) {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'airvibe-runtime-'));
  const p = rt.paths(data, platform);
  const calls = [];
  // the fake: uv venv makes the venv's programs, every call is recorded, `fail` names a call that exits 1
  const run = async (exe, args, opts) => {
    const what = `${path.basename(exe).replace(/\.exe$/, '')} ${args.slice(0, 2).join(' ')}`;
    calls.push({ exe, args, env: opts.env, what });
    if (fail && what.startsWith(fail)) { opts.line('boom'); return { code: 1, out: '' }; }
    if (args[0] === 'venv') { fs.mkdirSync(path.dirname(p.airvibe), { recursive: true }); fs.writeFileSync(p.airvibe, ''); fs.writeFileSync(p.python, ''); }
    if (args[1] === '--recommend') return { code: 0, out: 'note\n' + JSON.stringify(rec) + '\n' };
    if (args[0] === '-m') return { code: 0, out: 'doctor ok\nAIRVIBE_INSTALL_RESULT ' + JSON.stringify({ ok: true, code: 0, stage: 'done' }) + '\n' };
    return { code: 0, out: '' };
  };
  const o = { dataDir: data, engineDir: path.join(data, 'res', 'engine'), uv: 'uv', version: '1.0.0', platform, env: { PATH: 'x', VIRTUAL_ENV: 'C:/other' } };
  return { data, p, calls, run, o };
}

test('a first setup on a CPU PC: Python, packages, the recommendation, model, agent, then the engine path', async () => {
  const f = fixture();
  const steps = [];
  const res = await rt.setup({ ...f.o, languages: 'zh,en', keys: 'auto' }, f.run, { step: (id, st) => steps.push(`${id}:${st}`) });
  assert.equal(res.code, 0);
  assert.deepEqual(f.calls.map((c) => c.what), ['uv venv ' + f.p.venv, 'uv pip install', 'airvibe setup --recommend',
    'airvibe setup --stt', 'airvibe setup --agent']);
  assert.ok(f.calls[1].args.includes(`${f.o.engineDir}[win,llm,api,cpu,tts]`));
  assert.deepEqual(f.calls[3].args, ['setup', '--stt', 'sense_voice', '--no-skill', '--languages', 'zh,en', '--keys', 'auto', '--download']);
  assert.deepEqual(f.calls[4].args, ['setup', '--agent', 'codex']);  // auto: the recommended agent
  assert.deepEqual(steps, ['python:start', 'python:done', 'packages:start', 'packages:done', 'model:start', 'model:done',
    'agent:start', 'agent:done']);
  assert.equal(fs.readFileSync(f.p.enginePath, 'utf8').trim(), f.p.airvibe);
  assert.equal(rt.state(f.data, { version: '1.0.0', engineDir: f.o.engineDir, platform: 'win32' }), 'ok');
  assert.equal(rt.state(f.data, { version: '1.1.0', engineDir: f.o.engineDir, platform: 'win32' }), 'update');
  assert.deepEqual(JSON.parse(fs.readFileSync(f.p.env, 'utf8')), { HF_HOME: f.p.hfHome });
});

test('every step keeps its large files in the data folder and never runs inside another virtual environment', async () => {
  const f = fixture();
  await rt.setup({ ...f.o, china: true }, f.run);
  const env = f.calls[0].env;
  assert.equal(env.AIRVIBE_DATA, f.data);
  assert.equal(env.UV_CACHE_DIR, f.p.uvCache);
  assert.equal(env.UV_PYTHON_INSTALL_DIR, f.p.pythonDir);
  assert.equal(env.HF_HOME, f.p.hfHome);
  assert.equal(env.VIRTUAL_ENV, undefined);
  assert.equal(env.HF_ENDPOINT, rt.CHINA.HF_ENDPOINT);
  assert.equal(env.UV_DEFAULT_INDEX, rt.CHINA.UV_DEFAULT_INDEX);
  assert.equal(JSON.parse(fs.readFileSync(f.p.env, 'utf8')).HF_ENDPOINT, rt.CHINA.HF_ENDPOINT);
});

test('a GPU PC: CUDA PyTorch from its own index, then the engine extra', async () => {
  const f = fixture({ rec: GPU_REC });
  const res = await rt.setup({ ...f.o, agent: 'none' }, f.run);
  assert.equal(res.code, 0);
  const pips = f.calls.filter((c) => c.what === 'uv pip install').map((c) => c.args.slice(4));
  assert.deepEqual(pips[1], ['torch', '--index-url', 'https://download.pytorch.org/whl/cu128']);
  assert.deepEqual(pips[2], ['-e', `${f.o.engineDir}[qwen]`]);
  assert.ok(!f.calls.some((c) => c.args[1] === '--agent'));
});

test('failures give the install exit codes and the stage', async () => {
  let f = fixture({ fail: 'airvibe setup --stt' });
  let res = await rt.setup(f.o, f.run);
  assert.equal(res.code, rt.CODES.model);
  assert.equal(res.stage, 'model');
  assert.ok(!fs.existsSync(f.p.enginePath));
  f = fixture({ fail: 'uv pip install' });
  res = await rt.setup(f.o, f.run);
  assert.equal(res.code, 1);
  assert.equal(res.stage, 'packages');
  f = fixture({ rec: { ...CPU_REC, supported: false, why: 'less than 6.7 GB of RAM' } });
  res = await rt.setup(f.o, f.run);
  assert.equal(res.code, rt.CODES.unsupported);
  assert.match(res.error, /6\.7 GB/);
});

test('an agent that needs the user is not a failed install', async () => {
  const f = fixture({ fail: 'airvibe setup --agent' });
  const res = await rt.setup(f.o, f.run);
  assert.equal(res.code, 0);
  assert.equal(res.agentStatus, 'needs_user');
});

test('an update reinstalls the packages with the kept recommendation, no model or agent step', async () => {
  const f = fixture({ rec: GPU_REC });
  await rt.setup(f.o, f.run);
  f.calls.length = 0;
  const res = await rt.setup({ ...f.o, version: '1.1.0', update: true }, f.run);
  assert.equal(res.code, 0);
  assert.deepEqual(f.calls.map((c) => c.what), ['uv pip install', 'uv pip install', 'uv pip install']);
  assert.equal(res.agent, 'claude');
  assert.equal(rt.state(f.data, { version: '1.1.0', engineDir: f.o.engineDir, platform: 'win32' }), 'ok');
});

test('the summary is the engine\'s AIRVIBE_INSTALL_RESULT, written to the data folder; a failed setup stays failed', async () => {
  const f = fixture();
  const res = await rt.setup(f.o, f.run);
  let r = await rt.report(f.o, res, f.run);
  assert.equal(r.code, 0);
  assert.equal(JSON.parse(fs.readFileSync(f.p.result, 'utf8')).ok, true);
  r = await rt.report(f.o, { code: 4, stage: 'model', error: 'no network' }, f.run);
  assert.equal(r.code, 4);
  assert.equal(r.result.ok, false);
  assert.ok(f.calls.at(-1).args.includes('--no-selftest'));
  const g = fixture();  // no Python yet: a bare summary
  r = await rt.report(g.o, { code: 3, stage: 'python', error: 'no network' }, g.run);
  assert.deepEqual([r.code, r.result.stage], [3, 'python']);
});

test('the headless flags and the data folder pointer (UTF-16 from NSIS, or UTF-8)', () => {
  assert.deepEqual(rt.parseFlags(['x.exe', '--setup=headless', '--languages=zh,ja', '--engine=sense_voice', '--china', '--port=8791']),
    { languages: 'zh,ja', engine: 'sense_voice', keys: '', agent: 'auto', workdir: '', china: true, noModel: false, noSelftest: false, port: 8791 });
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'airvibe-pointer-'));
  const file = path.join(dir, 'data-dir');
  assert.equal(rt.readPointer(file), '');
  fs.writeFileSync(file, Buffer.concat([Buffer.from([0xff, 0xfe]), Buffer.from('D:\\测试 データ\\AirVibe\r\n', 'utf16le')]));
  assert.equal(rt.readPointer(file), 'D:\\测试 データ\\AirVibe');
  fs.writeFileSync(file, '\uFEFFE:\\AirVibe\n', 'utf8');
  assert.equal(rt.readPointer(file), 'E:\\AirVibe');
});

test('Python that does not download: the setup window learns it was Python, with what to do; the mirror when asked', async () => {
  let f = fixture({ fail: 'uv venv' });
  let r = await rt.ensurePython(f.o, f.run);
  assert.equal(r.code, rt.CODES.prerequisite);
  assert.equal(r.stage, 'python');
  assert.match(r.fix, /mainland China.*\/CHINA/);
  assert.equal(f.calls[0].env.UV_PYTHON_INSTALL_MIRROR, undefined);
  f = fixture();
  r = await rt.ensurePython({ ...f.o, china: true }, f.run);
  assert.equal(r.code, 0);
  assert.equal(f.calls[0].env.UV_PYTHON_INSTALL_MIRROR, rt.CHINA.UV_PYTHON_INSTALL_MIRROR);
  f = fixture({ fail: 'uv venv' });  // the headless setup's summary says it too
  const res = await rt.setup(f.o, f.run);
  assert.deepEqual([res.code, res.stage], [rt.CODES.prerequisite, 'python']);
  assert.match(res.fix, /\/CHINA/);
});

test('a new setup.log starts with a UTF-8 byte order mark, an existing one is left as it is', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'airvibe-log-'));
  const file = path.join(dir, 'setup.log');
  rt.startLog(file);
  fs.appendFileSync(file, '由于目标计算机积极拒绝，无法连接。\n');
  rt.startLog(file);
  const buf = fs.readFileSync(file);
  assert.deepEqual([...buf.subarray(0, 3)], [0xef, 0xbb, 0xbf]);
  assert.equal(buf.toString('utf8'), '﻿由于目标计算机积极拒绝，无法连接。\n');
});

test('no agent chosen: no step installs the agent skill; the agent step does', async () => {
  let f = fixture();
  await rt.setup({ ...f.o, agent: 'none', keys: 'auto' }, f.run);
  await rt.applyChoices({ ...f.o, keys: 'one', agent: 'none' }, f.run);
  const setups = f.calls.filter((c) => c.what.startsWith('airvibe setup') && c.args[1] !== '--recommend');
  assert.ok(setups.length >= 2 && setups.every((c) => c.args.includes('--no-skill')), JSON.stringify(setups.map((c) => c.args)));
  f = fixture();
  await rt.applyChoices({ ...f.o, agent: 'claude' }, f.run);
  assert.deepEqual(f.calls.map((c) => c.args), [['setup', '--agent', 'claude']]);
});

test('the project folder: the silent setup passes it with the model step, the window with its own step', async () => {
  let f = fixture();
  await rt.setup({ ...f.o, agent: 'none', workdir: 'D:\code\app' }, f.run);
  const model = f.calls.find((c) => c.args[1] === '--stt');
  assert.deepEqual(model.args.slice(model.args.indexOf('--workdir'), model.args.indexOf('--workdir') + 2), ['--workdir', 'D:\code\app']);
  f = fixture();
  await rt.applyChoices({ ...f.o, agent: 'claude', workdir: 'D:\code\app' }, f.run);
  assert.deepEqual(f.calls.map((c) => c.args), [['setup', '--workdir', 'D:\code\app', '--no-skill'], ['setup', '--agent', 'claude']]);
  f = fixture();
  await rt.applyChoices({ ...f.o, agent: 'claude' }, f.run);  // none chosen: the engine's own folder, nothing passed
  assert.deepEqual(f.calls.map((c) => c.args), [['setup', '--agent', 'claude']]);
});

test('step output as lines: UTF-8, or the system code page for a line that is not (uv\'s Windows errors)', () => {
  const gbk = Buffer.from([0xd3, 0xc9, 0xd3, 0xda, 0xc4, 0xbf, 0xb1, 0xea]);  // 由于目标 in GBK
  const d = rt.lineDecoder('gbk');
  const utf = Buffer.from('下载 ok\r\n', 'utf8');
  // a UTF-8 character cut between two reads, then a GBK line, then a last line without a newline
  assert.deepEqual(d.push(utf.subarray(0, 4)), []);
  assert.deepEqual(d.push(Buffer.concat([utf.subarray(4), Buffer.from('  cause: '), gbk, Buffer.from(' (os error 10061)\n')])),
    ['下载 ok', '  cause: 由于目标 (os error 10061)']);
  assert.deepEqual(d.push(Buffer.from('tail')), []);
  assert.deepEqual(d.end(), ['tail']);
  assert.equal(rt.ansiCodepage('zh-CN'), 'gbk');
  assert.equal(rt.ansiCodepage('zh-TW'), 'big5');
  assert.equal(rt.ansiCodepage('ja-JP'), 'shift_jis');
  assert.equal(rt.ansiCodepage('en-US'), 'windows-1252');
});
