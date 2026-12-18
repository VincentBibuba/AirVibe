[English](../en/agents.md) · **简体中文** · [日本語](../ja/agents.md)

# 编程 agent

AirVibe 驱动下面其中一个。AirVibe 从不替 agent 登录，也不会向你要 API key：你在终端里登录一次，key 由你自己设成环境变量。

```sh
airvibe setup --agent codex --workdir <项目文件夹>    # 接上一个（安装程序里用 --backend）
airvibe doctor                                        # 装好了没有、登录了没有
```

## Claude Code

`npm i -g @anthropic-ai/claude-code` 安装，在终端里运行一次 `claude` 并 `/login`（需要 Claude 套餐或 API key，都是付费的）。会话由
AirVibe 自己开：说「给解析器加个测试」；「新开一个会话，…」再开一个；「2号，…」对 2 号会话说；「撤销上一步」恢复上一步用 Claude Code 编辑工具改过的
文件（用命令行改的文件撤销不了，要用 git 退回）。

**0 号会话要花 token。** 用 Claude Code 时，不带编号的指令先交给 0 号：它拆任务、派给别的会话，结果回来后再告诉你。所以一条指令通常是三轮
（0 → 1 → 0）。2026-12-09 在一个小项目上用 Claude Code 的默认模型实测（token 是输入（含缓存的输入）加输出；美元是 Claude Code 报的按 API 价格
折算的金额）：

| 指令 | 0 号（两轮） | 1 号 | 整条指令 |
|---|---|---|---|
| 第一条（「修好 add 函数」） | 75,301 token | 77,948 token | 153,249 token，$0.36 |
| 之后每条（「加一个 sub 函数」） | 56,219 token | 55,473 token | 111,692 token，$0.05 |

也就是说每条指令大约一半的 token 花在 0 号上；0 号自己回答的指令（一个问题、被听错的「输入…」）也要一轮，约 2.7 万 token。用 Claude 套餐时
不另外收钱，但算进套餐的用量额度。想省下来，就在指令前带编号：「1号，…」直接交给 1 号，不经过 0 号（下一条不带编号的指令还是先到 0 号）。
要关掉 0 号：设置窗口 › **Vibe** › **0 号会话分派任务** 关掉（或 `airvibe config set vibe.orchestrator false`，立刻生效），之后不带编号的指令交给
你上一次用的会话。

**多个会话同时干活。** 一个要求里有互不相关的几部分时，0 号会分给几个会话，最多 100 个；在 git 仓库里，从 2 号开始每个会话用自己的
worktree，改动由你在控制台里合并。同时干活的数量在设置窗口 › **Vibe** › **同时干活的会话数**，多出来的排队。`auto` 按每个会话 0.75 GB
内存算（实测：没有 MCP 服务器 0.3 GB，挂了好几个 0.75 GB），并留出 4 GB：16 GB 的电脑空闲 8 GB 时约 5 个，32 GB 的电脑空闲 20 GB 时约 20 个。
闲置 10 分钟的会话会把内存还回来，你下一次发指令时接着原来的对话继续。
worktree 对 Claude Code、Codex、Gemini CLI 等 AirVibe 自己启动的代理都有效；仓库里还没有提交时，以及用 T3 Code 或 Orca 时（文件夹由它们
自己决定），没有单独的 worktree。

## 其他 agent 上的 0 号

用 Codex、Antigravity、Gemini CLI、DSH，或 AirVibe 通过 ACP 启动的其他 agent 时，0 号照样工作，它自己也跑在那个 agent 上：把不带编号的
指令拆开，同时分给几个会话，再把结果告诉你。「1号，…」不经过它，关掉的开关也是同一个。T3 Code 没有 0 号：由你自己分活（「2号，…」）。

- **它只做计划。** 做计划时，0 号用 agent 的只读模式（Codex、Gemini CLI、DSH），或者它请求的权限一律拒绝（Antigravity）。两样都没有的
  其他 agent，只能在提示里要求它别改文件。想让它自己动手，就说「0号，…」。
- **需要你的会话**（权限，或者该由你做的决定）会等你回答；活真正干完了，结果才交给 0 号。
- **干不下去的 agent**（额度用完、没登录、崩溃、15 分钟没动静）会带着原因结束这个任务。在你再对 0 号说话之前，它不会把这个任务重新派出去。
- **权限询问。** Antigravity 每次改文件、跑命令都要先问。默认的 `vibe.acp_permissions = "ask"` 下，它的每个会话都会停下来等你；
  想并行干活就设成 `"allow"`（见[下文](#acp-agent-的权限询问)）。

代价是更费。2026-12-17 实测：一条要求里有三件很小的事（一个函数、另一个函数、README 里几行字），由 0 号拆开，对比整条交给一个会话。
token 是 agent 自己报的数，大部分是缓存的输入：

| Agent | 拆给三个会话 | 其中 0 号 | 一个会话 |
|---|---|---|---|
| Codex，免费 ChatGPT 账号 | 76 秒，360,000 token | 79,000 | 46 秒，93,000 token |
| Antigravity，免费 Google 账号 | 85 秒，372,000 token | 72,000 | 69 秒，94,000 token |
| DSH（不报 token 数） | 41 秒 | | 13 秒 |
| Gemini CLI，免费 API key | 拆开了，随后被每分钟 5 次的限制拦下 | | 没测 |

这么小的活，交给一个会话（「1号，…」）又快又省。每一部分都要 agent 干上几分钟时，拆开才划算。免费的 Gemini key 次数太少，带不动几个
会话：把 **同时干活的会话数** 设成 1，或者用付费 key。

## Codex CLI

`npm i -g @openai/codex @agentclientprotocol/codex-acp`，然后 `codex login`（免费 ChatGPT 账号也能用，额度较低）。每个会话都通过适配器
跑在 Codex 上，0 号也一样。

## Gemini CLI 和 Antigravity

Gemini CLI（`npm i -g @google/gemini-cli`）只能用 [AI Studio](https://aistudio.google.com/apikey) 的免费 API key，放在
`GEMINI_API_KEY` 里（每天 250 次，Flash 模型）：免费的「用 Google 登录」档位已在 2026-06-18 结束。Antigravity CLI（`agy`）用免费的个人
Google 账号即可，每周有额度。

## Orca

[Orca](https://github.com/stablyai/orca) 在自己的窗口里跑很多 agent。用 `--agent orca` 时 AirVibe 只做语音：不点名的话交给一个负责
分派的指挥 bot；「Docs，…」交给名叫 Docs 的 bot；「现在都在干嘛」告诉你谁在干活、谁在等你。请关掉 Orca 自带的语音听写，免得按键冲突。

指挥 bot 也能像 0 号那样拆活：`airvibe setup --agent orca` 会打印给它的规则，可以用来新建 bot，也可以发一次给你已有的 bot。之后它给每个
互不相关的部分开一个 Orca 工人，各用自己的 worktree，跑在你点名的 agent 上（「…，用 Codex」），没点名就用 bot 自己的 agent，最后汇总；
它的每次回复 AirVibe 都会显示。2026-12-17 真机跑过，用的是带着这些规则的 Orca 聊天，不是 bot：一句话里给 Codex、Antigravity、DSH
各一件事，158 秒后三件都做完并汇总。在 Orca 里新开会话用哪个 agent，由 `vibe.orca_agent` 决定（默认 `claude`）。

## T3 Code

T3 Code 0.1.14 或更新版本，运行中并已登录 Claude Code 或 Codex，再装它的命令行（`npm i -g t3`）。每条指令都成为项目文件夹
（`--workdir`）里的一个 T3 Code 线程：你在 T3 Code 里能看到，回复会回到浮窗，也可以朗读。

## DeepSeek Harness（DSH）

`npm i -g @deepseek-ai/dsh`，然后运行一次 `dsh web`，在 Settings › Models 里保存你的 DeepSeek API key（或者设置
`DEEPSEEK_API_KEY`）。DSH 由 DeepSeek 按用量收费，不是订阅。`airvibe setup --agent dsh` 让每个会话都通过 ACP 跑在 DSH 上：
写入 `[vibe] agent = "dsh"` 和
`[vibe.acp_agents] dsh = "DSH_PERMISSION_MODE=danger-full-access dsh --profile acp"`（手动设置：
`airvibe config set vibe.acp_agents.dsh "DSH_PERMISSION_MODE=danger-full-access dsh --profile acp"`）。程序名前面
`名字=值` 形式的词只对这个 agent 的进程生效。在别的 agent 里说「DSH，……」也能叫到它。

**为什么关掉它的沙箱。** AirVibe 用 Claude Code 的「auto」权限模式运行它：没有沙箱，每一步也不询问。DSH 用同样的级别。
`DSH_PERMISSION_MODE=danger-full-access` 是 DSH 自带的 profile 读取的设置，选的是 DSH 的「danger-full-access」预设
（不用本地沙箱，审批策略为「never」）。开着 DSH 默认的沙箱时，Windows 上它的每条命令都可能报「sandbox-local: windows-acl
workspace grant failed … (Win32 5)」：DSH 改不了文件夹的权限，连 `git status` 都跑不了。

**风险。** 这样 DSH 能不经询问地修改、删除你的 Windows 用户能动的任何文件，运行任何命令；AirVibe 的权限询问拦不住它（这个
模式下 DSH 不发权限请求）。请在用 git 管理的项目文件夹里用它，不要让它接触到密钥等敏感文件。Claude Code 在 AirVibe 里也是
同样的级别，但它的 auto 模式还会用自己的分类器检查每一步；DSH 没有这样的检查。Claude Code 的 hook（比如拦危险命令的
PreToolUse hook）可以通过 DSH 的实验性插件 `@deepseek-ai/dsh-hooks-claude-code` 在 DSH 里运行；它传的是 DSH 自己的工具名
（`pwsh`、`bash`、`write`、`edit`），不是 Claude Code 的，hook 可能要自己换算。想保留 DSH 的沙箱，就把
`DSH_PERMISSION_MODE=danger-full-access` 从命令里去掉（这样在部分 Windows 电脑上会遇到上面的 Win32 5 错误）。

## ACP agent 的权限询问

`vibe.acp_permissions = "ask"`（默认）时，ACP agent 每次请求权限的那一步都会先被拒绝，再来问你；说「允许」就在下一回合执行，
设成 `"allow"` 则不问直接允许。这只对 agent 会来请求权限的步骤有效：不发权限请求就直接跑命令、写文件的 agent（比如默认设置下的
DSH）不会被它拦住。agent 会对哪些步骤请求权限，要在 agent 自己的设置里定。

## 其他 agent

GitHub Copilot CLI、Cursor 和其他 IDE 里的 agent，AirVibe 暂时还不能驱动。但听写照样能像打进任何窗口一样打进它们的聊天框：按住听写键说话。
想用语音按回车，先在 设置 › **听写** › **听写后按回车发送** 里选 **说到「发送」才按**（默认是 **不按**，也可以运行
`airvibe config set vibe.dictate_send said`），之后最后说「发送」就会按回车。

## 怎么说

| 说 | 交给 |
|---|---|
| 「跑一下测试」（不带编号） | 0 号，由它分派（T3 Code：你上一次用的会话），或 Orca 的指挥 bot |
| 「2号，…」 | 那个会话（0 到 9 号随时可以叫，10 到 100 号要已经开着） |
| 「新开一个会话，…」 | 一个新会话 |
| 「Codex，…」/「Gemini，…」 | 那个 agent 的会话（已安装时） |
| 「输入：…」 | 打进当前窗口 |
| 「撤销上一步」 | 恢复上一步改过的文件（Claude Code；命令行改的文件不行，用 git 退回） |
| 「对话模式」/「结束对话」 | 回复读出来，读完 AirVibe 接着听你回答 |

**已知限制**：只用一个键（没有听写键）时，听错时常会丢掉「输入」后面的冒号，所以以「输入」「打字」「type」开头的话都算打字，除非后面紧跟的词说明是在讲代码（「输入框…」「type hints…」）。像「type out a summary in the README」这样的指令会被打进当前窗口，而不是发给 agent：换个说法开头（「在 README 里写一段总结」），或者设一个听写键。
