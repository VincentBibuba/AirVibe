"""Stand-in for an ACP agent (``gemini --acp``, ``codex-acp``) used by tests: JSON-RPC 2.0 over stdio.

``--auth``: every new session needs a login first (ACP error -32000).
A prompt containing "edit" asks permission first; "shell" reports a tool call the way DSH does (kind "other",
the command only in rawInput); "push" asks permission with neither a title nor a kind; "stubborn" (as Gemini CLI) keeps working after a refusal until the client
sends session/cancel; "file" asks the client to read a file (AirVibe offers no
file system, so that is refused); "slow" takes half a second. The reply is "Done: <command>" plus markers:
[allowed] / [denied] for the permission, [prompt] when the worker prompt came along, [note] when AirVibe added
a note, [images: n] for screenshots. ``--modes``: the session has the modes of Codex (it starts in "agent").
A command that starts with "broke" fails as out of quota (as Gemini CLI says it), "signedout" as signed out, "die" ends the process, "stuck"
sends nothing more; "all-broke" anywhere fails too. "idonly" asks as DSH does, with the id of a tool call alone. As session 0 (its prompt carries a [status] line) "plan <text>" answers with <text> as it is, cut in two around a tool
call at "//", and "touch" asks to edit a file; [mode: x] and [dsh: x] say what it runs in. "usage" sends a usage_update (with a USD cost when it says "paid"), "counted" a count of the turn's own in the answer.
"""

import json
import os
import sys
import time

sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
AUTH = "--auth" in sys.argv
MODES = {"modes": {"currentModeId": "agent", "availableModes": [
    {"id": "read-only", "name": "Read-only"}, {"id": "agent", "name": "Auto review"}]}} if "--modes" in sys.argv else {}
NO_LOAD = "--no-load" in sys.argv  # as DSH: session/resume instead of session/load
_next = [1000]
_seen = []  # notifications the client sent while a request waited for its answer
_used = [9000]  # the context's tokens before the first command (the system prompt, tools)
sessions = 0
_cwd = {}  # session -> the cwd it was opened or loaded with


def out(obj):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **obj}) + "\n")
    sys.stdout.flush()


def update(sid, up):
    out({"method": "session/update", "params": {"sessionId": sid, "update": up}})


def chunk(sid, text):
    update(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}})


def ask(method, params):
    """A request to the client; waits for its answer (the client sends nothing else meanwhile)."""
    _next[0] += 1
    rid = _next[0]
    out({"id": rid, "method": method, "params": params})
    for line in sys.stdin:
        msg = json.loads(line)
        if msg.get("id") == rid and "method" not in msg:
            return msg
        if msg.get("method"):  # a notification meanwhile (session/cancel)
            _seen.append(msg["method"])
    sys.exit(0)


def orchestrate(sid, text):
    """One turn of session 0."""
    command = text.rpartition("[status]")[2].partition("\n")[2].removeprefix("[do it yourself]\n")
    marks = ["[first]"] if "You are session 0" in text else []
    marks += [f"[mode: {MODES['modes']['currentModeId']}]"] if MODES else []
    marks += [f"[dsh: {os.environ['DSH_PERMISSION_MODE']}]"] if "DSH_PERMISSION_MODE" in os.environ else []
    if "touch" in command or command == "0号，允许":
        ans = ask("session/request_permission", {
            "sessionId": sid, "toolCall": {"toolCallId": "t7", "title": "Edit calc.py", "kind": "edit"},
            "options": [{"optionId": "yes", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "no", "name": "Reject", "kind": "reject_once"}]})
        outcome = (ans.get("result") or {}).get("outcome", {})
        marks.append(f"[edit: {outcome.get('optionId', outcome.get('outcome'))}]")
    if "mute" in command:  # as Antigravity: refused, it ends the turn without a word
        return
    first, _, second = command.removeprefix("plan ").partition("//")
    chunk(sid, first if command.startswith("plan ") else "Told.")
    if second:
        update(sid, {"sessionUpdate": "tool_call", "toolCallId": "t8", "title": "Read README.md", "kind": "read"})
        chunk(sid, second)
    chunk(sid, "".join(" " + m for m in marks))


def prompt(rid, p):
    _seen.clear()  # a cancel belongs to the turn it came in
    sid = p["sessionId"]
    blocks = p["prompt"]
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    if text.startswith("[note] That was refused"):
        chunk(sid, '<dispatch to="1">fix calc.py</dispatch>')
        out({"id": rid, "result": {"stopReason": "end_turn"}})
        return
    said = text.rpartition("[status]")[2].partition("\n")[2] if "[status]" in text else text.split("\n\n")[-1]
    first = said.split()[0].strip(":,")
    if first == "broke" or "all-broke" in text:
        out({"id": rid, "error": {"code": 429, "message": "You exceeded your current quota, please check your plan. "
                                                          "More: https://example.com\n* limit: 5\nPlease retry in 52.1s."}})
        return
    if first == "signedout":
        out({"id": rid, "error": {"code": -32000, "message": "Authentication required"}})
        return
    if first == "die":
        chunk(sid, "half a rep")
        sys.exit(3)
    if first == "stuck":
        time.sleep(60)
    if "[status]" in text:
        orchestrate(sid, text)
        out({"id": rid, "result": {"stopReason": "end_turn"}})
        return
    images = sum(1 for b in blocks if b.get("type") == "image")
    command = text.split("\n\n")[-1]
    marks = []
    if "quiet" in text.lower():  # as Antigravity does under "ask": asks to edit, is refused, ends with no text
        ask("session/request_permission", {
            "sessionId": sid, "toolCall": {"toolCallId": "t5", "title": "Edit calc.py", "kind": "edit"},
            "options": [{"optionId": "yes", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "no", "name": "Reject", "kind": "reject_once"}]})
        out({"id": rid, "result": {"stopReason": "end_turn"}})
        return
    if "stubborn" in text.lower():  # as Gemini CLI does under "ask": refused, it keeps going until cancelled
        chunk(sid, "I'll fix calc.py. ")
        ans = ask("session/request_permission", {
            "sessionId": sid, "toolCall": {"toolCallId": "t6", "title": "Edit calc.py", "kind": "edit"},
            "options": [{"optionId": "yes", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "no", "name": "Reject", "kind": "reject_once"}]})
        if (ans.get("result") or {}).get("outcome", {}).get("optionId") == "yes":
            chunk(sid, "Done: fixed calc.py")
            out({"id": rid, "result": {"stopReason": "end_turn"}})
            return
        while "session/cancel" not in _seen:  # tries other ways (searching, other agents) until cancelled
            line = sys.stdin.readline()
            if not line:
                sys.exit(0)
            if json.loads(line).get("method"):
                _seen.append(json.loads(line)["method"])
        _seen.remove("session/cancel")
        out({"id": rid, "result": {"stopReason": "cancelled"}})
        return
    chunk(sid, "Let me look. ")
    update(sid, {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "thinking"}})
    update(sid, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Read README.md", "kind": "read",
                 "status": "pending"})
    if "edit" in text.lower():
        ans = ask("session/request_permission", {
            "sessionId": sid, "toolCall": {"toolCallId": "t2", "title": "Edit README.md", "kind": "edit"},
            "options": [{"optionId": "always", "name": "Always allow", "kind": "allow_always"},
                        {"optionId": "yes", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "no", "name": "Reject", "kind": "reject_once"}]})
        chosen = (ans.get("result") or {}).get("outcome", {}).get("optionId")
        marks.append({"yes": "[allowed]", "always": "[always]"}.get(chosen, "[denied]"))
    if "shell" in text.lower():  # as DSH does: a generic kind and title, the command only in rawInput
        update(sid, {"sessionUpdate": "tool_call", "toolCallId": "t3", "title": "pwsh", "kind": "other",
                     "status": "in_progress", "rawInput": {"description": "Run git status", "command": "git status"}})
    if "push" in text.lower():  # a permission request with neither a title nor a kind
        ans = ask("session/request_permission", {
            "sessionId": sid, "toolCall": {"toolCallId": "t4", "rawInput": {"command": "git push origin main",
                                                                           "description": "Push the branch"}},
            "options": [{"optionId": "yes", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "no", "name": "Reject", "kind": "reject_once"}]})
        chosen = (ans.get("result") or {}).get("outcome", {}).get("optionId")
        marks.append("[pushed]" if chosen == "yes" else "[not pushed]")
    if "idonly" in text.lower():
        update(sid, {"sessionUpdate": "tool_call", "toolCallId": "t9", "title": "edit", "kind": "other",
                     "rawInput": {"file_path": "calc.py"}})
        ans = ask("session/request_permission", {
            "sessionId": sid, "toolCall": {"toolCallId": "t9"}, "options": [{"optionId": "yes", "kind": "allow_once"}]})
        marks.append("[edited]" if (ans.get("result") or {}).get("outcome", {}).get("optionId") == "yes" else "[stopped]")
    if "where" in text.lower():  # the folder it was started in and the one the session was opened with
        marks += [f"[in {os.path.basename(os.getcwd())}]", f"[session in {os.path.basename(_cwd.get(sid, ''))}]"]
    if "env" in text.lower():  # what the client set for this process
        marks.append(f"[env {os.environ.get('AIRVIBE_FAKE_ENV', '-')}]")
    if "file" in text.lower():
        ans = ask("fs/read_text_file", {"sessionId": sid, "path": "README.md"})
        marks.append("[no fs]" if "error" in ans else "[fs]")
    if "slow" in text.lower():
        time.sleep(0.5)
    update(sid, {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": "completed"})
    if "voice coding sessions" in text:
        marks.append("[prompt]")
    if "[note]" in text:
        marks.append("[note]")
    if images:
        marks.append(f"[images: {images}]")
    for piece in ("Done: ", command, *(" " + m for m in marks)):
        chunk(sid, piece)
    if "usage" in text.lower():  # as DSH does: the context's size, no cost; "paid": a cost in USD as well
        _used[0] += 1500
        update(sid, {"sessionUpdate": "usage_update", "used": _used[0], "size": 1048576,
                     **({"cost": {"amount": 0.012 * _used[0] / 1500, "currency": "USD"}} if "paid" in text else {})})
    out({"id": rid, "result": {"stopReason": "end_turn", **(
        {"usage": {"inputTokens": 900, "outputTokens": 100, "totalTokens": 16000}} if "counted" in text else {})}})


for line in sys.stdin:
    msg = json.loads(line)
    method, rid, p = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if method == "initialize" and not (p.get("clientInfo") or {}).get("version"):
        out({"id": rid, "error": {"code": -32603, "message": "Internal error"}})  # as gemini-cli 0.72 does
    elif method == "initialize":
        out({"id": rid, "result": {"protocolVersion": 1, "authMethods": [{"id": "login", "name": "Log in"}],
                                   "agentCapabilities": {"promptCapabilities": {"image": True}, **(
                                       {"sessionCapabilities": {"resume": {}}} if NO_LOAD else {"loadSession": True})}}})
    elif method == "session/new":
        if AUTH:
            out({"id": rid, "error": {"code": -32000, "message": "Authentication required"}})
        else:
            sessions += 1
            _cwd[f"fake-acp-{sessions:04d}"] = p.get("cwd", "")
            out({"id": rid, "result": {"sessionId": f"fake-acp-{sessions:04d}", **MODES}})
    elif method == "session/set_mode" and MODES:
        MODES["modes"]["currentModeId"] = p["modeId"]
        out({"id": rid, "result": {}})
    elif method == ("session/resume" if NO_LOAD else "session/load"):
        if str(p.get("sessionId", "")).startswith("fake-acp"):
            _cwd[p["sessionId"]] = p.get("cwd", "")
            chunk(p["sessionId"], "an old reply, replayed")  # history replay: the client must not show it
            out({"id": rid, "result": MODES})
        else:
            out({"id": rid, "error": {"code": -32002, "message": "no such session"}})
    elif method == "session/prompt":
        prompt(rid, p)
    elif rid is not None:
        out({"id": rid, "error": {"code": -32601, "message": f"unknown method {method}"}})
