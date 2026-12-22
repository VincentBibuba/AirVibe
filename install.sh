#!/usr/bin/env bash
# AirVibe install for AI agents and scripts on macOS and Linux. Safe to run again.
#
# The same flags and output as install.ps1 (Windows): no questions with --yes, the speech engine and the coding
# agent chosen by flag or detected, `airvibe doctor`, a self-test (the engine starts and answers /health; the
# speech model transcribes a bundled clip; no microphone, no key press), clear exit codes, and one last line:
#   AIRVIBE_INSTALL_RESULT {json}
# INSTALL_FOR_AI.md is the procedure around it.
#
#   ./install.sh --yes --dry-run
#   ./install.sh --yes --engine auto --backend auto
#
# Flags (also --name=value):
#   --yes            ask nothing: installs uv (official script, into ~/.local/bin) when it is missing. Never
#                    installs Homebrew, Git or Node.js, never signs in, never uses sudo.
#   --dry-run        print the machine and the plan, change nothing
#   --engine NAME    auto (default) | sense_voice | funasr_nano | whisper (CPU on a Mac) | qwen3_asr_gpu |
#                    funasr_nano_gpu (Linux with an NVIDIA GPU)
#   --languages L    the languages the user speaks, comma-separated: zh, zh-Hant, ja, en, ko, es, ... (one: that
#                    language's best engine; two or more: speech that switches language); mixed = zh,ja,en.
#                    Default: the system's language and English
#   --backend NAME   auto (default) | none | claude | codex | gemini | antigravity | dsh | orca | t3code
#   --workdir PATH   the project folder the agent works in
#   --data-dir PATH  settings, models and caches (uv, Python, Hugging Face)
#   --port N         the engine's port (default 8770)
#   --china          mirrors reachable from mainland China
#   --no-model       do not download the speech model now (the self-test is skipped too)
#   --no-selftest    skip the self-test
#   --reinstall      rebuild engine/.venv
#   --no-app         macOS: skip the overlay app
#   --launcher-only  macOS: only write "AirVibe.command" again (with --data-dir, --port) and stop
#
# Exit codes: 0 installed and the self-test passed; 1 a step failed; 2 bad flags; 3 the user must install
# something first; 4 the speech model did not download; 5 installed, but the self-test failed; 6 this machine
# is not supported.
#
# On macOS it also installs the overlay app when Node.js is there (or use the .dmg) and writes "AirVibe.command".
# The keys to hold and typing into other apps need AirVibe (Electron) allowed under Accessibility; screen
# context is not on macOS (docs/en/macos.md).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
ENGINE="$ROOT/engine"
VENV="$ENGINE/.venv"
PY="$VENV/bin/python"
AIRVIBE="$VENV/bin/airvibe"
MARK="AIRVIBE_INSTALL_RESULT"

YES=0; DRY=0; ENGINE_NAME=auto; LANGS=""; BACKEND=auto; WORKDIR=""; DATADIR=""; PORT=0; CHINA=0
NOMODEL=0; NOSELFTEST=0; REINSTALL=0; KEYS=""; NOAPP=0; LAUNCHER_ONLY=0; launcher=""

step() { printf '\n== %s\n' "$1"; }
ok() { printf '  ok  %s\n' "$1"; }
warn() { printf '  !   %s\n' "$1"; }
has() { command -v "$1" >/dev/null 2>&1; }
json_str() { local s=${1//\\/\\\\}; s=${s//\"/\\\"}; s=${s//$'\n'/ }; printf '"%s"' "$s"; }

# a summary without Python (bad flags, or nothing to run the report with yet)
bare() {  # code stage error fix
  local os; os=$(uname -s)
  printf '%s {"ok": %s, "code": %s, "stage": %s, "error": %s, "fix": %s, "repo": %s, "machine": {"os": %s, "arch": %s}}\n' \
    "$MARK" "$([ "$1" = 0 ] && echo true || echo false)" "$1" "$(json_str "$2")" "$(json_str "$3")" "$(json_str "$4")" \
    "$(json_str "$ROOT")" "$(json_str "$os")" "$(json_str "$(uname -m)")"
  exit "$1"
}

one_of() {  # value choices...
  local v=$1; shift
  for c in "$@"; do [ "$v" = "$c" ] && return 0; done
  return 1
}

# ---------------------------------------------------------------- flags
while [ $# -gt 0 ]; do
  arg=$1; shift
  case "$arg" in
    --*=*) name=${arg%%=*}; value=${arg#*=}; has_value=1 ;;
    --*) name=$arg; value=""; has_value=0 ;;
    *) bare 2 flags "unexpected argument: $arg" "see the flags at the top of install.sh" ;;
  esac
  case "$name" in
    --yes) YES=1; continue ;;
    --dry-run) DRY=1; continue ;;
    --china) CHINA=1; continue ;;
    --no-model) NOMODEL=1; continue ;;
    --no-selftest) NOSELFTEST=1; continue ;;
    --reinstall) REINSTALL=1; continue ;;
    --no-app) NOAPP=1; continue ;;
    --launcher-only) LAUNCHER_ONLY=1; continue ;;
    --install-node) continue ;;  # a Windows flag: Node.js is installed by the user here
    --help|-h) sed -n '2,37p' "$0"; exit 0 ;;
    --engine|--languages|--backend|--workdir|--data-dir|--port|--keys) ;;
    *) bare 2 flags "unknown flag: $name" "see the flags at the top of install.sh" ;;
  esac
  if [ $has_value = 0 ]; then
    [ $# -gt 0 ] || bare 2 flags "$name needs a value" ""
    value=$1; shift
  fi
  case "$name" in
    --engine) one_of "$value" auto qwen3_asr_gpu funasr_nano_gpu whisper funasr_nano sense_voice \
                || bare 2 flags "--engine must be auto, sense_voice, funasr_nano, whisper, qwen3_asr_gpu or funasr_nano_gpu" ""
              ENGINE_NAME=$value ;;
    --languages) printf '%s' "$value" | grep -Eq '^(mixed|[a-z]{2}(-Hant)?(,[a-z]{2}(-Hant)?)*)$'                    || bare 2 flags "--languages must be mixed or language codes separated by commas (zh,ja,en)" ""
                 LANGS=$value ;;
    --backend) one_of "$value" auto none claude codex gemini antigravity dsh orca t3code \
                 || bare 2 flags "--backend must be auto, none, claude, codex, gemini, antigravity, dsh, orca or t3code" ""
               BACKEND=$value ;;
    --keys) one_of "$value" auto keyboard mouse pause one || bare 2 flags "--keys must be auto, keyboard, mouse, pause or one" ""
            KEYS=$value ;;
    --workdir) WORKDIR=$value ;;
    --data-dir) DATADIR=$value ;;
    --port) case "$value" in ''|*[!0-9]*) bare 2 flags "--port needs a number" "" ;; esac; PORT=$value ;;
  esac
done

# A shell word that reads back as the same text: single quotes, each ' written as '"'"' (a backslash-escaped path
# is not portable: macOS bash 3.2 writes printf %q of CJK letters split by backslashes, which corrupts the path)
shell_word() {  # text
  local s=$1 r="'\"'\"'"
  s=${s//"'"/$r}
  printf "'%s'" "$s"
}
# "AirVibe.command": the data folder and the model cache as shell words, so a path with spaces or with
# Chinese or Japanese letters reaches the app as it is
write_launcher() {  # data-folder
  launcher="$ROOT/AirVibe.command"
  {
    echo '#!/bin/bash'
    echo '# written by install.sh; run it again to change this. open -a: macOS asks Electron (this app), not'
    echo '# Terminal, for the Accessibility and microphone permissions'
    echo 'cd "$(dirname "$0")"'
    printf 'open -n -a "$PWD/app/node_modules/electron/dist/Electron.app" --args "$PWD/app" --airvibe-data=%s' "$(shell_word "$1")"
    [ "$PORT" -gt 0 ] && printf ' --airvibe-port=%s' "$PORT"
    [ -n "${HF_HOME:-}" ] && printf ' --hf-home=%s' "$(shell_word "$HF_HOME")"
    echo
  } > "$launcher"
  chmod +x "$launcher"
}
if [ $LAUNCHER_ONLY = 1 ]; then
  [ -n "$DATADIR" ] || DATADIR="${AIRVIBE_DATA:-$HOME/Library/Application Support/AirVibe}"
  write_launcher "$DATADIR"
  echo "launcher: $launcher"
  exit 0
fi

case "$(uname -s)" in
  Darwin|Linux) ;;
  *) bare 6 machine "install.sh is for macOS and Linux" "run install.ps1 on Windows" ;;
esac
# The data folder is AirVibe's only when it is new or empty, carries the marker airvibe-data.txt, or is an older
# install's (config.toml starting with "# AirVibe settings" and nothing but AirVibe's names next to it). A folder of
# the user's own files gets a AirVibe folder inside it, else AirVibe-data, else the install stops:
# uninstalling must never delete the user's files.
data_usable() {
  [ -e "$1" ] || return 0
  [ -f "$1/airvibe-data.txt" ] && return 0
  [ -z "$(ls -A "$1" 2>/dev/null)" ] && return 0
  [ -f "$1/config.toml" ] || return 1
  case "$(head -n 1 "$1/config.toml")" in "# AirVibe settings"*) ;; *) return 1 ;; esac
  local n
  for n in $(ls -A "$1"); do
    case "$n" in
      runtime|python|cache|models|undo|vibe_audio|sessions|modes|config.toml|settings.json|vibe.json|vocabulary.json|\
overlay.json|api-token|engine-path|engine-advice-shown|install-result.json|.write-test|dictation_log.jsonl|\
airvibe-data.txt|vibe_*.json|*.log) ;;
      *) return 1 ;;
    esac
  done
  return 0
}
if [ -n "$DATADIR" ]; then
  asked=$DATADIR
  if data_usable "$asked"; then :
  elif data_usable "$asked/AirVibe"; then DATADIR="$asked/AirVibe"
  elif data_usable "$asked/AirVibe-data"; then DATADIR="$asked/AirVibe-data"
  else bare 2 data "the data folder $asked and the AirVibe and AirVibe-data folders inside it already hold other files" "run it again with --data-dir set to an empty or new folder"
  fi
  [ "$DATADIR" != "$asked" ] && echo "  !   $asked already holds other files: AirVibe's data goes to $DATADIR"
  mkdir -p "$DATADIR" || bare 1 setup "cannot create $DATADIR" "pick a folder you can write to"
  DATADIR=$(cd "$DATADIR" && pwd)
  chmod 700 "$DATADIR" 2>/dev/null || true  # only this user may open it: the API token, the dictation log
  [ -f "$DATADIR/airvibe-data.txt" ] || printf '%s\n' "AirVibe data folder. Uninstalling AirVibe may delete what AirVibe made in it." > "$DATADIR/airvibe-data.txt"
  export AIRVIBE_DATA="$DATADIR"
  : "${UV_CACHE_DIR:=$DATADIR/cache/uv}" "${UV_PYTHON_INSTALL_DIR:=$DATADIR/python}" "${HF_HOME:=$DATADIR/cache/huggingface}"
  export UV_CACHE_DIR UV_PYTHON_INSTALL_DIR HF_HOME
fi
[ "$PORT" -gt 0 ] && export AIRVIBE_PORT=$PORT
if [ $CHINA = 1 ]; then
  export UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple
  export UV_PYTHON_INSTALL_MIRROR=https://registry.npmmirror.com/-/binary/python-build-standalone
  export HF_ENDPOINT=https://hf-mirror.com
fi
[ -d "$HOME/.local/bin" ] && case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) PATH="$HOME/.local/bin:$PATH" ;; esac

# python -m airvibe.install_report with the engine's own Python, else a Python 3.11+ that is already there (the
# module needs only the standard library); never downloads one
report() {  # code stage extra-args...
  local code=$1 stage=$2 rc; shift 2
  local args=(-m airvibe.install_report --code "$code" --stage "$stage" --engine "$ENGINE_NAME" --repo "$ROOT" "$@")
  [ -n "$LANGS" ] && args+=(--languages "$LANGS")
  cd "$ENGINE" || bare "$code" "$stage" "no engine folder" ""
  if [ -n "${AIRVIBE_REPORT_PYTHON:-}" ]; then "$AIRVIBE_REPORT_PYTHON" "${args[@]}"; rc=$?  # tests: their own Python
  elif [ -x "$PY" ]; then "$PY" "${args[@]}"; rc=$?
  elif has uv; then
    # uv without a Python 3.11 to 3.13 (a dry run downloads nothing): a result of its own, not a failed summary
    uv python find '>=3.11,<3.14' >/dev/null 2>&1 || bare 3 python       "uv found no Python 3.11 to 3.13 to describe this machine with (a dry run downloads nothing)"       "run the install without --dry-run: it brings Python 3.12 through uv (INSTALL_FOR_AI.md step 3)"
    uv run -q --no-project --no-python-downloads --python '>=3.11,<3.14' python "${args[@]}"; rc=$?
  elif has python3 && python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then python3 "${args[@]}"; rc=$?
  else bare "$code" "$stage" "no Python 3.11+ yet to write the full summary" "install uv: https://docs.astral.sh/uv/"
  fi
  if [ $rc != 0 ] && [ $rc != "$code" ] && [ $rc != 5 ] && [ $rc != 6 ]; then  # never ok:true without the summary
    bare "$([ "$code" = 0 ] && echo 1 || echo "$code")" "$stage" "the summary itself failed (exit $rc)" "run the same command again"
  fi
  exit $rc
}

fail() {  # code stage message fix
  printf '  X   %s\n' "$3"
  [ -n "$4" ] && printf '      fix: %s\n' "$4"
  if [ -x "$PY" ]; then report "$1" "$2" --no-selftest; fi
  bare "$1" "$2" "$3" "$4"
}

# ---------------------------------------------------------------- dry run: nothing is changed
[ $DRY = 1 ] && report 0 plan --dry-run --backend "$BACKEND"

# ---------------------------------------------------------------- uv and Python
step "Python (through uv)"
if ! has uv; then
  if [ $YES = 0 ]; then
    printf 'uv (a small Python manager from astral.sh) is not installed. Install it into ~/.local/bin? [Y/n] '
    read -r a; case "$a" in ''|[yY]*) ;; *) fail 3 prerequisites "uv is needed" "https://docs.astral.sh/uv/getting-started/installation/" ;; esac
  fi
  if [ $CHINA = 1 ] && has python3; then
    python3 -m pip install --user -q uv -i "$UV_DEFAULT_INDEX" || fail 3 prerequisites "could not install uv from PyPI" "https://docs.astral.sh/uv/"
  elif has curl; then
    curl -LsSf https://astral.sh/uv/install.sh | sh || fail 3 prerequisites "the uv installer failed" "https://docs.astral.sh/uv/"
  else
    fail 3 prerequisites "neither curl nor uv is installed" "install uv: https://docs.astral.sh/uv/getting-started/installation/"
  fi
  PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  has uv || fail 3 prerequisites "uv was installed but is not on PATH yet" "open a new terminal and run this again"
fi
ok "$(uv --version)"
if [ $REINSTALL = 1 ] && [ -d "$VENV" ]; then rm -rf "$VENV"; ok "removed the old engine/.venv"; fi
if [ ! -x "$PY" ]; then uv venv -q --python 3.12 "$VENV" || fail 1 setup "uv venv failed" "see the lines above"; fi
ok "Python: $("$PY" --version)"

# ---------------------------------------------------------------- packages
step "Engine packages"
# a package folder that an update renamed or removed keeps only its compiled files (__pycache__, not in git): it goes
for d in "$ENGINE"/*/; do
  if [ -n "$(find "$d" -type f -name '*.pyc' | head -1)" ] && [ -z "$(find "$d" -type f ! -name '*.pyc' | head -1)" ]; then
    rm -rf "$d"; ok "removed what an older version left: $d"
  fi
done
uv pip install -q --python "$PY" -e "$ENGINE[llm,api,cpu,audio,tts]" \
  || fail 1 packages "the engine's packages did not install" "see the lines above; docs/en/troubleshooting.md"
lang_args=(); [ -n "$LANGS" ] && lang_args=(--languages "$LANGS")
rec=$("$AIRVIBE" setup --recommend --stt "$ENGINE_NAME" ${lang_args[@]+"${lang_args[@]}"}) || fail 1 packages "airvibe setup --recommend failed" ""
field() { printf '%s' "$rec" | "$PY" -c "import json,sys; v=json.load(sys.stdin)['$1']; print(str(v).lower() if isinstance(v, bool) else v)"; }
ENGINE_NAME=$(field engine)
[ "$(field supported)" = true ] || fail 6 machine "$(field why)" "AirVibe needs a computer with more RAM (README: Computer requirements)"
ok "speech engine: $ENGINE_NAME, tier $(field tier)"
printf '      %s
' "$(field why)"
if [ "$(field torch)" = true ]; then
  [ "$(uname -s)" = Linux ] || fail 6 machine "$ENGINE_NAME needs an NVIDIA GPU" "run again with --engine auto"
  idx=$(field torch_index)
  step "PyTorch with CUDA ($idx) and the $ENGINE_NAME packages: about 3 GB"
  uv pip install -q --python "$PY" torch --index-url "https://download.pytorch.org/whl/$idx" || fail 1 packages "PyTorch did not install" ""
  uv pip install -q --python "$PY" -e "$ENGINE[$(field extra)]" || fail 1 packages "the $ENGINE_NAME packages did not install" ""
  [ "$("$PY" -c 'import torch; print(torch.cuda.is_available())')" = True ] \
    || fail 1 packages "PyTorch sees no CUDA GPU" "update the NVIDIA driver, then: ./install.sh --reinstall"
elif [ "$(field extra)" = gpu ] || [ "$(field extra)" = whisper ]; then  # Whisper: faster-whisper (and CUDA)
  uv pip install -q --python "$PY" -e "$ENGINE[$(field extra)]" || fail 1 packages "the Whisper packages did not install" ""
fi

# ---------------------------------------------------------------- settings and speech model
step "Settings and speech model"
setup_args=(setup --stt "$ENGINE_NAME" ${lang_args[@]+"${lang_args[@]}"})
[ "$PORT" -gt 0 ] && setup_args+=(--port "$PORT")
[ -n "$KEYS" ] && setup_args+=(--keys "$KEYS")
if [ $NOMODEL = 1 ]; then setup_args+=(--no-download); else setup_args+=(--download); fi
"$AIRVIBE" "${setup_args[@]}" || fail 4 model "the speech model did not download" "run again (it resumes); from mainland China add --china"

# ---------------------------------------------------------------- the coding agent
if [ "$BACKEND" = auto ]; then
  rec=$("$AIRVIBE" setup --recommend)
  BACKEND=$(field agent)
  ok "agent found: $BACKEND"
fi
status=none; note=""
if [ "$BACKEND" != none ]; then
  step "Wiring $BACKEND"
  agent_args=(setup --agent "$BACKEND")
  [ -n "$WORKDIR" ] && agent_args+=(--workdir "$WORKDIR")
  if out=$("$AIRVIBE" "${agent_args[@]}"); then status=ready; else status=needs_user; note=$(printf '%s' "$out" | tail -n 4 | tr '\n' '|'); fi
  printf '%s\n' "$out" | sed 's/^/      /'
fi

if [ "$(uname -s)" = Darwin ]; then
  # the overlay app from this folder (Node.js 18+ needed; the .dmg is the other way, docs/en/macos.md)
  step "Overlay app (Electron)"
  data=$("$AIRVIBE" setup --show | "$PY" -c "import json,sys; print(json.load(sys.stdin)['data_dir'])")
  mkdir -p "$data" && printf '%s\n' "$AIRVIBE" > "$data/engine-path"  # where the packaged app finds the engine
  if [ $NOAPP = 1 ]; then app="skipped (--no-app)"
  elif ! has node; then app="skipped: Node.js is not installed (https://nodejs.org, then run this again; or use the .dmg)"
  # Electron's download is cached in the data folder (not ~/Library/Caches/electron): the uninstall removes it with it
  elif (cd "$ROOT/app" && electron_config_cache="${electron_config_cache:-$data/cache/electron}" npm ci --no-audit --no-fund); then
    write_launcher "$data"
    app="installed"
    ok "launcher: $launcher"
  else app="failed: npm ci (see the lines above; docs/en/troubleshooting.md)"; fi
  # the engine alone shows no window: say why there is no "AirVibe.command" to double-click
  if [ -z "$launcher" ]; then warn "the app is not installed, so there is no AirVibe.command: $app"; fi
else app="not installed by install.sh (Linux: engine only)"; fi
extra=(--backend "$BACKEND" --backend-status "$status" --app "$app")
[ -n "${launcher:-}" ] && extra+=(--launcher "$launcher")
[ -n "$note" ] && extra+=(--backend-note "$note")
{ [ $NOSELFTEST = 1 ] || [ $NOMODEL = 1 ]; } && extra+=(--no-selftest)
step "airvibe doctor and the self-test"
report 0 done "${extra[@]}"
