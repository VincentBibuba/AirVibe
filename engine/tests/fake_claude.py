"""Stand-in for `claude -p --input-format stream-json --output-format stream-json` used by tests."""

import json
import sys

sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")


def out(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


RESUMED = sys.argv[sys.argv.index("--resume") + 1] if "--resume" in sys.argv else ""
out({"type": "system", "subtype": "init", "session_id": RESUMED or "fake-session-0001", "apiKeySource": "none", "permissionMode": sys.argv[sys.argv.index("--permission-mode") + 1]})
for line in sys.stdin:
    msg = json.loads(line)
    text = msg["message"]["content"]
    if isinstance(text, list):  # screenshots + text: say how many images came along
        n = sum(1 for c in text if c.get("type") == "image")
        text = "".join(c.get("text", "") for c in text if c.get("type") == "text") + f" [images: {n}]"
    # a subscription reports how much of its limits is used
    out({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "unifiedWindows": {
        "five_hour": {"utilization": 0.06, "resetsAt": 1796209200, "status": "allowed"},
        "seven_day": {"utilization": 0.89, "resetsAt": 1796274000, "status": "allowed_warning"}}}})
    out({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": "echo hi", "description": "Say hi"}}]}})
    out({"type": "user", "message": {"content": [{"type": "tool_result", "content": "hi"}]}})
    for piece in ("Done: ", text):
        out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": piece}}})
    out({"type": "result", "subtype": "success", "result": "Done: " + text, "total_cost_usd": 0.01,
         "model_usage_since_last_result": {"m": {"inputTokens": 10, "outputTokens": 5, "cacheReadInputTokens": 100,
                                                 "cacheCreationInputTokens": 20}}})
