[English](../en/agents.md) · [简体中文](../zh-CN/agents.md) · **日本語**

# コーディングエージェント

AirVibe は次のどれかを動かします。AirVibe がエージェントに代わってサインインすることはなく、API キーを求めることもありません：サインインは
ターミナルで一度だけご自身で行い、キーはご自身で環境変数に設定します。

```sh
airvibe setup --agent codex --workdir <プロジェクトのフォルダ>    # 1 つつなぐ（インストーラーでは --backend）
airvibe doctor                                                  # 入っているか、サインイン済みか
```

## Claude Code

`npm i -g @anthropic-ai/claude-code` で入れ、ターミナルで一度 `claude` を起動して `/login`（Claude のプランか API キー、どちらも有料）。
セッションは AirVibe が自分で開きます：「パーサーにテストを追加して」と話す、「新しいセッション、…」でもう 1 つ、「2番、…」で 2 番に、
「元に戻して」で直前のステップが Claude Code の編集ツールで変えたファイルを戻します（コマンドで変えたファイルは対象外なので git で
戻してください）。

**0 番はトークンを使います。** Claude Code では、番号のない指示はまず 0 番に届き、0 番が段取りを決めてほかのセッションに渡し、結果が戻ったら
あなたに伝えます。そのため 1 つの指示はふつう 3 ターン（0 → 1 → 0）になります。2026-12-09 に小さなプロジェクトで Claude Code の既定の
モデルを使って測った値です（トークンは入力（キャッシュ分を含む）と出力の合計、ドルは Claude Code が出す API 料金換算の額）：

| 指示 | 0 番（2 ターン） | 1 番 | 指示全体 |
|---|---|---|---|
| 最初の 1 つ（「add 関数を直して」） | 75,301 トークン | 77,948 トークン | 153,249 トークン、$0.36 |
| 2 つ目以降（「sub 関数を追加して」） | 56,219 トークン | 55,473 トークン | 111,692 トークン、$0.05 |

つまり指示ごとのトークンの約半分が 0 番の分で、0 番が自分で答える指示（質問や、聞き間違えた「入力して…」）も 1 ターン、約 2.7 万トークン
かかります。Claude のプランでは別料金にはなりませんが、プランの使用量の上限には数えられます。節約したいときは指示の頭に番号を付けます：
「1番、…」は 0 番を通らずにそのまま 1 番へ届きます（次の番号なしの指示はまた 0 番へ）。0 番を止めるには、設定ウィンドウ › **Vibe** ›
**セッション 0 が仕事を振る** をオフにします（`airvibe config set vibe.orchestrator false`、すぐ反映）。そのあと番号のない指示は最後に使った
セッションに届きます。

**複数のセッションを同時に。** 互いに関係のない部分がある依頼は、0 番が複数のセッション（最大 100）に分けます。git リポジトリでは 2 番から
あとのセッションがそれぞれの worktree で作業し、変更はコンソールで取り込みます。同時に作業する数は設定ウィンドウ › **Vibe** ›
**同時に作業するセッション数** で決め、あふれた分は順番を待ちます。`auto` は 1 セッション 0.75 GB（実測：MCP サーバーなし 0.3 GB、いくつか
ありで 0.75 GB）で数え、4 GB を残します：空き 8 GB の 16 GB のパソコンで約 5、空き 20 GB の 32 GB のパソコンで約 20 です。
10 分使わなかったセッションはメモリを返し、次の指示で同じ会話を続けます。
worktree は Claude Code、Codex、Gemini CLI など AirVibe が自分で起動するエージェントで使えます。リポジトリにまだコミットがないときと、
T3 Code・Orca（フォルダは向こうが決めます）では専用の worktree はありません。0 番は Claude Code だけです：ほかのエージェントでは
自分で仕事を割り振ります（「2番、…」）。

## Codex CLI

`npm i -g @openai/codex @agentclientprotocol/codex-acp` のあと `codex login`（無料の ChatGPT アカウントでも使えますが上限は低め）。
どのセッションもアダプター経由で Codex で動きます。

## Gemini CLI と Antigravity

Gemini CLI（`npm i -g @google/gemini-cli`）は [AI Studio](https://aistudio.google.com/apikey) の無料 API キーを `GEMINI_API_KEY` に
入れた場合だけ使えます（1 日 250 回、Flash モデル）。無料の「Google でログイン」枠は 2026-06-18 に終了しました。Antigravity CLI（`agy`）
は無料の個人 Google アカウントで使え、週ごとの上限があります。

## Orca

[Orca](https://github.com/stablyai/orca) は自分のウィンドウで多くのエージェントを動かします。`--agent orca` のとき AirVibe は声の担当です：
名前を言わない発話は振り分け役のコマンド bot へ、「Docs、…」は Docs という bot へ、「今どうなってる」で作業中・あなた待ちがわかります。
キーがぶつからないよう、Orca 自身の音声入力はオフにしてください。

## T3 Code

T3 Code 0.1.14 以降を Claude Code か Codex にサインインした状態で起動し、CLI（`npm i -g t3`）を入れます。指示はどれもプロジェクト
フォルダ（`--workdir`）の T3 Code スレッドになり、T3 Code 上で見え、返答はオーバーレイに戻って読み上げもできます。

## DeepSeek Harness（DSH）

`npm i -g @deepseek-ai/dsh` のあと `dsh web` を一度起動し、Settings › Models に DeepSeek の API キーを保存します
（または `DEEPSEEK_API_KEY` を設定）。DSH は DeepSeek の従量課金で、サブスクリプションではありません。
`airvibe setup --agent dsh` で、どのセッションも ACP 経由で DSH で動きます。`[vibe] agent = "dsh"` と
`[vibe.acp_agents] dsh = "DSH_PERMISSION_MODE=danger-full-access dsh --profile acp"` を書きます（手で設定するなら
`airvibe config set vibe.acp_agents.dsh "DSH_PERMISSION_MODE=danger-full-access dsh --profile acp"`）。プログラム名の前の
`名前=値` の形の語は、そのエージェントのプロセスにだけ設定されます。ほかのエージェントからは「DSH、…」で呼べます。

**サンドボックスを切る理由。** AirVibe は Claude Code を「auto」権限モードで動かします。サンドボックスはなく、ステップごとの
確認もありません。DSH も同じ水準にします。`DSH_PERMISSION_MODE=danger-full-access` は DSH 付属のプロファイルが読む設定で、
DSH の「danger-full-access」プリセット（ローカルのサンドボックスなし、承認ポリシー「never」）を選びます。DSH 既定の
サンドボックスのままだと、Windows ではコマンドがすべて「sandbox-local: windows-acl workspace grant failed … (Win32 5)」で
失敗することがあり、DSH がフォルダの権限を変えられず `git status` も動きませんでした。

**リスク。** この設定の DSH は、あなたの Windows ユーザーが触れるファイルならどれでも確認なしに変更・削除でき、どんなコマンドも
実行できます。AirVibe の許可確認では止まりません（このモードの DSH は許可を求めません）。git で管理しているプロジェクト
フォルダで使い、秘密情報には届かないようにしてください。AirVibe の Claude Code も同じ水準ですが、auto モードは各ステップを
独自の分類器でも確認します。DSH にはその確認がありません。Claude Code のフック（危険なコマンドを止める PreToolUse フックなど）は、
DSH の実験的プラグイン `@deepseek-ai/dsh-hooks-claude-code` で DSH でも動かせます。渡されるのは DSH 自身のツール名（`pwsh`、
`bash`、`write`、`edit`）で Claude Code の名前ではないので、フック側で読み替えが要ることがあります。DSH のサンドボックスを
残したい場合は、コマンドから `DSH_PERMISSION_MODE=danger-full-access` を外してください（一部の Windows では上の Win32 5
エラーが出ます）。

## ACP エージェントの許可確認

`vibe.acp_permissions = "ask"`（既定）では、ACP エージェントが許可を求めたステップをいったん拒否してあなたに確認します。
「許可」と言うと次のターンで実行し、`"allow"` にすると確認せずに許可します。これはエージェントが許可を求めてくるステップにだけ
効きます。許可を求めずにコマンドを実行したりファイルを書いたりするエージェント（たとえば初期設定の DSH）は止まりません。
どのステップで許可を求めるかはエージェント側の設定で決まります。

## ほかのエージェント

GitHub Copilot CLI、Cursor などの IDE のエージェントは、まだ AirVibe から動かせません。それでも音声入力はほかのウィンドウと同じように
チャット欄へ入力できます：音声入力キーを押して話します。声で Enter も押すには、先に 設定画面 › **音声入力** ›
**入力後に Enter で送信** を **「送信」と言ったとき** にします（初期設定は **押さない**。`airvibe config set vibe.dictate_send said`
でも可）。そのあと最後に「送信」と言うと Enter を押します。

## 話し方

| 話す内容 | 届く先 |
|---|---|
| 「テストを実行して」（番号なし） | あなたのセッション（Claude Code：0 番が割り振る）、または Orca のコマンド bot |
| 「2番、…」 | そのセッション（0〜9 番はいつでも、10〜100 番は開いているとき） |
| 「新しいセッション、…」 | 新しいセッション |
| 「Codex、…」/「Gemini、…」 | そのエージェントのセッション（入っている場合） |
| 「入力して：…」 | 手前のウィンドウに入力 |
| 「元に戻して」 | 直前のステップのファイルを戻す（Claude Code。コマンドで変えたファイルは対象外：git で戻す） |
| 「会話モード」/「会話終了」 | 返答を読み上げ、そのあと AirVibe があなたの答えを聞く |

**既知の制限**：キー 1 つだけ（音声入力キーなし）の設定では、音声認識が「入力して」のあとの区切りをよく落とすため、「入力して」「タイプして」「type」で始まる言葉はすべて入力として扱います（すぐ後ろの言葉がコードの話を示す「type hints…」などは除く）。「type out a summary in the README」のような指示はエージェントに送られず、手前のウィンドウに入力されます。別の言い方で始めるか（「README に要約を書いて」）、音声入力キーを設定してください。
