'use strict';
// The engine's environment without the session that started the app (the same rule as engine/airvibe/childenv.py).
// Started from a shell inside a Claude Code session or an Orca agent, the app would hand ORCA_AGENT_SESSION_ID
// and the like to the engine, and through it to every orca and claude process: orca then acts as that agent
// and claude thinks it is that session's child. A few CLAUDE_CODE_* variables are user settings and stay.

const STRIP_PREFIXES = ['ORCA_', 'CLAUDE_CODE_'];
const STRIP_NAMES = new Set(['CLAUDECODE', 'CLAUDE_PID', 'CLAUDE_EFFORT', 'CLAUDE_AGENT_SDK_VERSION']);
const KEEP = new Set(['CLAUDE_CODE_GIT_BASH_PATH', 'CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_VERTEX',
  'CLAUDE_CODE_USE_FOUNDRY', 'CLAUDE_CODE_OAUTH_TOKEN']);

function inherited(name) {
  const key = String(name).toUpperCase();
  if (KEEP.has(key)) return false;
  return STRIP_NAMES.has(key) || STRIP_PREFIXES.some((p) => key.startsWith(p));
}

function childEnv(base = process.env, extra = {}) {
  const env = {};
  for (const [k, v] of Object.entries(base)) if (!inherited(k)) env[k] = v;
  return { ...env, ...extra };
}

module.exports = { childEnv, inherited };
