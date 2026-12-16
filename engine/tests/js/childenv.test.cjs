// The engine's environment (app/src/childenv.js) under node: the launching session's variables are dropped.
// Run by tests/test_childenv.py, which sends an environment on stdin and compares the result with
// airvibe.childenv; alone: echo '{"CLAUDECODE":"1","PATH":"/bin"}' | node tests/js/childenv.test.cjs
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const { childEnv, inherited } = require(path.join(__dirname, '..', '..', '..', 'app', 'src', 'childenv.js'));

assert.deepEqual(childEnv({ ORCA_AGENT_SESSION_ID: 's', CLAUDECODE: '1', CLAUDE_PID: '1', PATH: '/bin' }, { AIRVIBE_DATA: 'd' }),
  { PATH: '/bin', AIRVIBE_DATA: 'd' });
assert.equal(inherited('claude_code_session_id'), true);
assert.equal(inherited('CLAUDE_CODE_GIT_BASH_PATH'), false);
assert.equal(inherited('ANTHROPIC_API_KEY'), false);

let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', (d) => { input += d; });
process.stdin.on('end', () => { process.stdout.write(JSON.stringify(input.trim() ? childEnv(JSON.parse(input)) : {})); });
