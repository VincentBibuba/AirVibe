#!/usr/bin/env bash
# CI on macOS: build the unsigned app (.dmg and .zip, arm64) and start it once against the engine that
# install.sh installed: it must start the engine (/health answered) and create its overlay window. No key hook
# (AIRVIBE_NO_KEYHOOK=1), no key press, no permission asked; the app writes what it saw (AIRVIBE_SMOKE) and quits.
#
#   bash tools/mac_app_smoke.sh DATA_DIR PORT      # from the repository root, after install.sh
set -euo pipefail
DATA=${1:?data folder}; PORT=${2:-8779}
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/app"
[ -d node_modules/electron ] || npm ci --no-audit --no-fund
CSC_IDENTITY_AUTO_DISCOVERY=false npx electron-builder --mac dmg zip --arm64 --publish never
ls -la dist
APP=$(ls -d dist/mac-arm64/*.app | head -1)
# a broken signature starts here but not where the app was downloaded (macOS calls it damaged)
codesign --verify --deep --strict "$APP" || { echo "the app's signature is broken"; exit 1; }
BIN="$APP/Contents/MacOS/$(basename "$APP" .app)"
SMOKE="$ROOT/app/dist/smoke.json"
rm -f "$SMOKE"
AIRVIBE_ENGINE="$ROOT/engine/.venv/bin/airvibe" AIRVIBE_DATA="$DATA" AIRVIBE_PORT="$PORT" AIRVIBE_NO_KEYHOOK=1 AIRVIBE_SMOKE="$SMOKE" \
  "$BIN" > "$ROOT/app/dist/app.log" 2>&1 &
PID=$!
for _ in $(seq 1 180); do [ -s "$SMOKE" ] && break; kill -0 $PID 2>/dev/null || break; sleep 1; done
sleep 2
kill $PID 2>/dev/null || true
tail -n 40 "$ROOT/app/dist/app.log" || true
[ -s "$SMOKE" ] || { echo "the app wrote no smoke result"; exit 1; }
cat "$SMOKE"; echo
python3 - "$SMOKE" <<'EOF'
import json
import sys

s = json.load(open(sys.argv[1]))
assert s["platform"] == "darwin" and s["packaged"], s
assert s["engineUp"], f"the engine did not answer /health: {s}"
assert s["overlay"], f"no overlay window: {s}"
print("the packaged app started the engine and its overlay")
EOF
