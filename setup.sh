#!/usr/bin/env bash
# AirVibe on macOS / Linux, for development: the engine and its tests. To install it for use (or to let an AI
# agent install it), run install.sh instead (INSTALL_FOR_AI.md).
#
# What works here: the engine, its API, the microphone (sounddevice), the agent drivers (Claude Code, Codex,
# Gemini, Orca), `airvibe doctor`, `airvibe selftest` and the tests. What does not yet: the hold-to-talk and
# dictation keys, typing into other windows and reading the text around the cursor (they use Windows APIs).
# See README "Platforms".
#
#   ./setup.sh            # engine venv + CPU speech engine + tests
#   ./setup.sh --china    # mirrors reachable from mainland China
set -euo pipefail
cd "$(dirname "$0")"
if [[ "${1:-}" == "--china" ]]; then
  export UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple
  export UV_PYTHON_INSTALL_MIRROR=https://registry.npmmirror.com/-/binary/python-build-standalone
  export HF_ENDPOINT=https://hf-mirror.com
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "uv is needed: https://docs.astral.sh/uv/getting-started/installation/ (curl -LsSf https://astral.sh/uv/install.sh | sh)"
  exit 1
fi
cd engine
[[ -x .venv/bin/python ]] || uv venv --python 3.12
uv pip install --python .venv/bin/python -e ".[llm,api,cpu,audio]" faster-whisper huggingface_hub pytest pytest-asyncio ruff
.venv/bin/python -m pytest -q
# a CPU speech model (airvibe.models picks by CPU threads; macOS has no CUDA). Linux with an NVIDIA GPU: install a
# CUDA PyTorch and ".[qwen]" yourself, then `.venv/bin/airvibe setup --stt auto --download`.
if [[ "$(uname)" == "Darwin" ]]; then stt=auto; else stt=sense_voice; fi
.venv/bin/airvibe setup --stt "$stt" --no-download || true
.venv/bin/airvibe doctor || true
echo
echo "Engine installed. The keys and the overlay app are Windows-only for now; see README (Platforms)."
