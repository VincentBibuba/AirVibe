"""Stand-in for the kept-alive `claude -p` the ClaudeCodeProvider drives.

Each reply reports input tokens that grow with every message in this process (like a real conversation),
and every process appends "<pid> <prompt>" to the file named by AIRVIBE_FAKE_LOG, so tests can see restarts
(an interrupt control request is logged as "<pid> <interrupt>" and answered).
"""

import json
import os
import sys

sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
if os.environ.get("AIRVIBE_FAKE_ARGS"):  # the command line, one JSON list per process
    with open(os.environ["AIRVIBE_FAKE_ARGS"], "a", encoding="utf-8") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
if os.environ.get("AIRVIBE_FAKE_ENV"):  # the names in this process's environment, one JSON list per process
    with open(os.environ["AIRVIBE_FAKE_ENV"], "a", encoding="utf-8") as f:
        f.write(json.dumps(sorted(os.environ)) + "\n")
seen = 0
while line := sys.stdin.readline():  # not "for line in sys.stdin": its read-ahead blocks on a pipe
    msg = json.loads(line)
    if msg.get("type") == "control_request":  # an interrupt: every reply here is already complete
        with open(os.environ["AIRVIBE_FAKE_LOG"], "a", encoding="utf-8") as f:
            f.write(f"{os.getpid()} <{msg['request']['subtype']}>\n")
        sys.stdout.write(json.dumps({"type": "control_response", "response": {
            "subtype": "success", "request_id": msg["request_id"], "response": {}}}) + "\n")
        sys.stdout.flush()
        continue
    prompt = msg["message"]["content"]
    seen += 1
    with open(os.environ["AIRVIBE_FAKE_LOG"], "a", encoding="utf-8") as f:
        f.write(f"{os.getpid()} {prompt}\n")
    reply = "ok"
    if os.environ.get("AIRVIBE_FAKE_ECHO"):  # answer with the prompt itself; "slow ..." prompts take half a second
        import time

        reply = prompt
        if prompt.startswith("slow"):
            time.sleep(0.5)
    sys.stdout.write(json.dumps({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": reply}}}) + "\n")
    sys.stdout.write(json.dumps({"type": "result", "subtype": "success", "result": reply,
                                 "usage": {"input_tokens": 1000, "cache_read_input_tokens": 50_000 * seen}}) + "\n")
    sys.stdout.flush()
