**English** · [简体中文](../zh-CN/agents.md) · [日本語](../ja/agents.md)

# Coding agents

AirVibe drives one of these. AirVibe never signs in for an agent and never asks for an API key: you sign in once in
a terminal, and keys come from environment variables you set yourself.

```sh
airvibe setup --agent codex --workdir <project folder>    # wire one (or --backend with the installers)
airvibe doctor                                            # is it installed and signed in
```

## Claude Code

Install `npm i -g @anthropic-ai/claude-code`, run `claude` once and `/login` (a Claude plan or an API key, both
paid). AirVibe runs its sessions itself: say "add a test for the parser"; "new session, …" opens another;
"task two, …" talks to session 2 (pause after the number); "undo" puts back the files the last step changed with Claude Code's edit
tools (files changed by shell commands are not covered: go back with git).

**Session 0 costs tokens.** With Claude Code, a command without a number first goes to session 0, which plans,
hands the work to another session and tells you the result when it comes back: one command is usually three
turns (0 → 1 → 0). Measured on 2026-12-09 with Claude Code's default model on a small project (tokens are input
including cached input, plus output; dollars are the API-price equivalent Claude Code reports):

| Command | Session 0 (two turns) | Session 1 | Whole command |
|---|---|---|---|
| the first one ("fix the add function") | 75,301 tokens | 77,948 tokens | 153,249 tokens, $0.36 |
| each later one ("add a sub function") | 56,219 tokens | 55,473 tokens | 111,692 tokens, $0.05 |

So session 0 is about half of each command's tokens, and a command it answers itself (a question, a misheard
"type: …") is still one turn of about 27,000 tokens. On a Claude plan this is not billed, but it counts toward
the plan's usage limits. To save it, start the command with a number: "task one, …" goes straight to
session 1, without session 0 (the next command without a number goes to session 0 again). To turn session 0 off,
switch off settings window › **Vibe** › **Session 0 hands out work** (`airvibe config set vibe.orchestrator false`,
applies at once): commands without a number then go to the session you used last.

**Several sessions at once.** When a request has parts that do not depend on each other, session 0 gives them to
several sessions, up to 100; in a git repository each from session 2 on works in its own worktree, and you merge its
changes in the console. How many work at the same time is settings window › **Vibe** › **Sessions working at the same
time**; the rest wait their turn. `auto` counts 0.75 GB of memory per session (measured: 0.3 GB without MCP servers,
0.75 GB with several) and keeps 4 GB free: about 5 sessions on a 16 GB computer with 8 GB free, about 20 on a 32 GB
one with 20 GB free. A session idle for 10 minutes gives its memory back; your next command continues the same
conversation. Worktrees work with Claude Code, Codex, Gemini CLI and the other agents AirVibe starts itself; without a
commit in the repository, and with T3 Code or Orca (they choose the folder themselves), there is no own worktree.

## Session 0 on the other agents

With Codex, Antigravity, Gemini CLI, DSH or another agent AirVibe starts over ACP, session 0 works the same way and
runs on that agent too: it splits a command without a number, hands the parts to several sessions at once, and tells you
the results. "Task one, …" skips it, and the same switch turns it off. With T3 Code there is no session 0: you give the
sessions their work yourself ("session 2, …").

- **It only plans.** While it plans, session 0 runs in the agent's read-only mode (Codex, Gemini CLI, DSH), or what it
  asks permission for is refused (Antigravity). Of another agent with neither, it is only asked not to change files. Say
  "…, do it yourself" when it should do the work.
- **A session that needs you** (a permission, or a decision that is yours) waits for your answer; its result reaches
  session 0 only when the work is done.
- **An agent that cannot go on** (no quota left, signed out, crashed, silent for 15 minutes) ends its task with the
  reason. Session 0 does not hand that task out again until you say something to it.
- **Permission asks.** Antigravity asks before every edit and command. With the default `vibe.acp_permissions = "ask"`
  each of its sessions therefore stops for you; for work in parallel set it to `"allow"` (see
  [below](#permission-asks-with-acp-agents)).

It costs more. Measured on 2026-12-17: one request with three very small tasks (a function, another function, a few
lines of README), split by session 0 against the whole request given to one session. Tokens are the agent's own count,
most of them cached input:

| Agent | Split over three sessions | Of that, session 0 | One session |
|---|---|---|---|
| Codex, free ChatGPT account | 76 s, 360,000 tokens | 79,000 | 46 s, 93,000 tokens |
| Antigravity, free Google account | 85 s, 372,000 tokens | 72,000 | 69 s, 94,000 tokens |
| DSH (gives no count) | 41 s | | 13 s |
| Gemini CLI, free API key | split, then stopped by the limit of 5 requests a minute | | not measured |

Tasks this small are faster and cheaper in one session: "task one, …". Splitting pays when each part takes the agent
minutes. A free Gemini key allows too few requests for several sessions; set **Sessions working at the same time** to 1,
or use a paid key.

## Codex CLI

`npm i -g @openai/codex @agentclientprotocol/codex-acp`, then `codex login` (a free ChatGPT account works, with
lower limits). Every session runs on Codex through its adapter, session 0 too.

## Gemini CLI and Antigravity

Gemini CLI (`npm i -g @google/gemini-cli`) works only with a free API key from
[AI Studio](https://aistudio.google.com/apikey) in `GEMINI_API_KEY` (250 requests a day, Flash models): the free
"Sign in with Google" tier ended on 2026-06-18. Antigravity CLI (`agy`) works with a free personal Google
account and a weekly quota.

## Orca

[Orca](https://github.com/stablyai/orca) runs many agents in its own window. With `--agent orca` AirVibe is the
voice: speech without a name goes to one command bot that dispatches it; "Docs, …" reaches the bot named Docs;
"status" says who works and who waits for you. Turn Orca's own voice dictation off so the keys do not collide.

The command bot can split work as session 0 does: `airvibe setup --agent orca` prints the rules for it, for a new bot or
to send once to the one you have. It then starts one Orca worker for each independent part, in a worktree of its own, on
the agent you name ("…, on Codex") or on its own, and sums up at the end; AirVibe shows each of its replies. Run
for real on 2026-12-17 with an Orca chat that had these rules, in place of a bot: one sentence with a task each for Codex,
Antigravity and DSH, all three done and summed up after 158 s. The agent a new session opens on in Orca is
`vibe.orca_agent` (`claude` by default).

## T3 Code

T3 Code 0.1.14 or newer, running with Claude Code or Codex signed in, and its CLI (`npm i -g t3`). Every command
becomes a T3 Code thread in the project folder (`--workdir`): you see it in T3 Code, the reply comes back to the
overlay and can be read aloud.

## DeepSeek Harness (DSH)

`npm i -g @deepseek-ai/dsh`, then run `dsh web` once and save your DeepSeek API key under Settings › Models (or
set `DEEPSEEK_API_KEY`). DSH is billed per use by DeepSeek, not a subscription. `airvibe setup --agent dsh` runs
every session on DSH over ACP: it writes `[vibe] agent = "dsh"` and
`[vibe.acp_agents] dsh = "DSH_PERMISSION_MODE=danger-full-access dsh --profile acp"` (by hand:
`airvibe config set vibe.acp_agents.dsh "DSH_PERMISSION_MODE=danger-full-access dsh --profile acp"`). Words of the
form `NAME=value` before the program are set for that agent's process only. "DSH, …" reaches it from another agent.

**Why its sandbox is off.** AirVibe runs Claude Code in its "auto" permission mode: no sandbox and no prompt for
each step. DSH gets the same level. `DSH_PERMISSION_MODE=danger-full-access` is the setting DSH's own profiles
read; it selects DSH's "danger-full-access" preset (no local sandbox, approval policy "never"). With DSH's default
sandbox, every command on Windows can fail with "sandbox-local: windows-acl workspace grant failed … (Win32 5)":
DSH could not change the folder's permissions, so not even `git status` ran.

**The risk.** DSH can then change or delete any file your Windows user can and run any command, without asking;
AirVibe's permission asks do not stop it (DSH sends none in this mode). Use it in a project folder under git and
keep secrets out of its reach. Claude Code under AirVibe has the same level, but its auto mode also checks each
step with a classifier of its own; DSH has no such check. Claude Code hooks (for example a PreToolUse hook that
blocks dangerous commands) can run in DSH through its experimental `@deepseek-ai/dsh-hooks-claude-code` plugin;
it passes DSH's own tool names (`pwsh`, `bash`, `write`, `edit`), not Claude Code's, so a hook may need to map
them. To keep DSH's sandbox, take `DSH_PERMISSION_MODE=danger-full-access` out of the command (and expect the
Win32 5 error above on some Windows PCs).

## Permission asks with ACP agents

With `vibe.acp_permissions = "ask"` (the default) AirVibe refuses each step an ACP agent asks permission for and
asks you; "allow" runs it in the next turn, and `"allow"` allows such steps without asking. This works only for
the steps the agent asks about: an agent that runs commands or writes files without sending a permission request
(DSH as it comes, for example) is not stopped by it. What an agent asks about is set in the agent itself.

## Other agents

GitHub Copilot CLI, Cursor and other IDE agents are not driven by AirVibe yet. Dictation still types into their
chat box like into any window: hold the dictation key and speak. To press Enter by voice, first set settings
window › **Dictation** › **Press Enter after dictating** to **When you end with "send it"** (it is **Never** by
default, or `airvibe config set vibe.dictate_send said`); then end with "send it".

## What to say

| Say | Goes to |
|---|---|
| "run the tests" (no number) | session 0, which hands out the work (T3 Code: the session you used last), or Orca's command bot |
| "task two, …" (also "number two, …", "session two, …") | that session: 0 to 9 at any time, 10 to 100 once it is open |
| "new session, …" | a new session |
| "Codex, …" / "Gemini, …" | a session of that agent, when it is installed |
| "type: …" | typed into the focused window |
| "undo" | puts back the last step's files (Claude Code; not files changed by shell commands: use git) |
| "conversation mode" / "end conversation" | replies read aloud, then AirVibe listens for your answer |

**Known limit**: with one key only (no dictation key), speech recognition often drops the colon after "type", so anything that starts with "type", "dictate", 「输入」 or 「入力して」 is typed, unless the next word makes it about code ("type hints …", 「输入框…」). A command such as "type out a summary in the README" is then typed into the focused window instead of going to the agent: start it another way ("write a summary in the README"), or set a dictation key.
