#!/usr/bin/env bash
# Remove AirVibe from this Mac or Linux computer: what install.sh and the app put outside this folder.
#
#   bash uninstall.sh --dry-run    # list what would go; change nothing
#   bash uninstall.sh --yes        # remove it without asking
#
# Removes: the AirVibe skill it installed for Claude Code (~/.claude/skills/airvibe) and for Codex / Gemini CLI
# (~/.agents/skills/airvibe), only when AirVibe installed them; the app's own folder; what AirVibe made in its data
# folder (settings, learned words, the dictation log, CPU speech models; --data-dir, else the one
# "AirVibe.command" names (install.sh --data-dir), else AIRVIBE_DATA, else the default), then that folder if nothing
# else is in it (a file of yours there stays); engine/.venv, app/node_modules and "AirVibe.command" in this folder. With --models also the speech models in the Hugging
# Face cache (Qwen3-ASR, Fun-ASR-Nano, faster-whisper).
#
# When this copy's app or engine is running (started from this folder), it is stopped first: the question says so,
# and --yes stops it without asking (--dry-run only lists it).
#
# Lists but never removes: uv, and its Python and cache when they are not in the data folder, the vibe-N git
# worktrees in your own repositories, the AirVibe app from the .dmg in /Applications, and this folder itself.
#
# Flags: --yes, --dry-run, --keep-data, --models, --data-dir PATH. Exit codes: 0 done; 1 something could not be
# removed; 2 bad flags. The last line is AIRVIBE_UNINSTALL_RESULT {json}.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
MARK="AIRVIBE_UNINSTALL_RESULT"
YES=0; DRY=0; KEEP=0; MODELS=0; DATA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --yes) YES=1 ;;
    --dry-run) DRY=1 ;;
    --keep-data) KEEP=1 ;;
    --models) MODELS=1 ;;
    --data-dir=*) DATA=${1#*=} ;;
    --data-dir) shift; DATA=${1:-} ;;
    *) printf '%s {"ok": false, "error": "unknown flag: %s"}\n' "$MARK" "$1"; exit 2 ;;
  esac
  shift
done
# what install.sh wrote into this copy's launcher: --<product>-data='...' (the name may be an older one) and --hf-home='...', single-quoted shell
# words with each ' written as '"'"' (read back here without running the file)
launcher_value() {  # flag name
  local line rest out="" q="'" dq='"'
  line=$(grep -m1 -e "--$1=" "$ROOT/AirVibe.command" 2>/dev/null) || return 0
  rest=${line#*--$1=}
  while :; do
    case "$rest" in
      "$q"*) rest=${rest#"$q"}; out+=${rest%%"$q"*}; rest=${rest#*"$q"} ;;
      "$dq$q$dq"*) out+=$q; rest=${rest#"$dq$q$dq"} ;;
      *) break ;;
    esac
  done
  printf '%s' "$out"
}
LDATA=$(launcher_value "$(grep -o -m1 -e '--[a-z]*-data=' "$ROOT/AirVibe.command" 2>/dev/null | head -1 | sed 's/^--//; s/=$//')"); LHF=$(launcher_value hf-home)
if [ -z "$DATA" ]; then DATA=$LDATA; fi
if [ -z "$DATA" ]; then DATA=${AIRVIBE_DATA:-}; fi
if [ -z "$DATA" ]; then
  if [ "$(uname -s)" = Darwin ]; then DATA="$HOME/Library/Application Support/AirVibe"
  else DATA="${XDG_DATA_HOME:-$HOME/.local/share}/airvibe"; fi
fi
NAMED=""; [ -n "$LDATA" ] && [ "$DATA" = "$LDATA" ] && NAMED=" (named in AirVibe.command)"
if [ "$(uname -s)" = Darwin ]; then APPDATA_DIR="$HOME/Library/Application Support/airvibe"
else APPDATA_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/airvibe"; fi
HF="${LHF:-${HF_HOME:-$HOME/.cache/huggingface}}"
HF_IN_DATA=0; case "${HF%/}/" in "${DATA%/}/"*) HF_IN_DATA=1 ;; esac

# What AirVibe makes in its data folder (setup, engine, app; the Windows installer's list). Names only AirVibe
# uses go from any data folder; generic ones (models, cache, python, *.log) only from a folder that is AirVibe's:
# it carries the marker airvibe-data.txt (install.sh writes it), or it is an older install's (config.toml starting
# with "# AirVibe settings" and nothing but these names next to it). A data folder that was the user's own folder
# keeps everything else; the folder goes only when that left it empty.
is_fixed() {
  case "$1" in
    api-token|engine-path|dictation_log.jsonl|setup.log|install-result.json|vibe_*.json|engine.log*) return 0 ;;
  esac
  return 1
}
is_own() {
  is_fixed "$1" && return 0
  case "$1" in
    runtime|python|cache|models|undo|vibe_audio|sessions|modes|config.toml|settings.json|vibe.json|vocabulary.json|\
overlay.json|engine-advice-shown|.write-test|airvibe-data.txt|*.log) return 0 ;;
  esac
  return 1
}
data_entries() { find "$DATA" -mindepth 1 -maxdepth 1 -exec basename {} \; 2>/dev/null; }
data_is_ours() {
  [ -f "$DATA/airvibe-data.txt" ] && return 0
  [ -f "$DATA/config.toml" ] || return 1
  case "$(head -n 1 "$DATA/config.toml")" in "# AirVibe settings"*) ;; *) return 1 ;; esac
  [ -z "$(data_entries | while IFS= read -r n; do is_own "$n" || echo "$n"; done)" ]
}
DATA_OURS=0
removable() { if [ $DATA_OURS = 1 ]; then is_own "$1"; else is_fixed "$1"; fi; }

plan=(); kept=(); manual=(); removed=(); failed=()
for skill in "$HOME/.claude/skills/airvibe" "$HOME/.agents/skills/airvibe"; do
  if [ -f "$skill/.installed-by-airvibe" ]; then plan+=("$skill")
  elif [ -e "$skill" ]; then kept+=("$skill (a skill AirVibe did not install)"); fi
done
[ -e "$APPDATA_DIR" ] && plan+=("$APPDATA_DIR")
# the .dmg's app keeps its own folder under its product name
pd="$HOME/Library/Application Support/AirVibe"
[ "$(uname -s)" = Darwin ] && [ -e "$pd" ] && [ "$pd" != "$DATA" ] && [ "$pd" != "$APPDATA_DIR" ] && plan+=("$pd")
DATA_PLANNED=0
if [ $KEEP = 1 ]; then
  if [ -e "$DATA" ]; then
    kept+=("$DATA$NAMED (--keep-data)")
    [ -n "$NAMED" ] && manual+=("the data folder named in AirVibe.command stays: $DATA (settings, logs, speech models); delete it when you no longer need it")
  fi
elif [ "${DATA#/}" = "$DATA" ] || [ -z "${DATA//\//}" ]; then  # not a full path, or the root itself
  kept+=("$DATA (not a full folder path: nothing is removed there)")
elif [ -e "$DATA" ]; then
  plan+=("$DATA"); DATA_PLANNED=1
  data_is_ours && DATA_OURS=1
  theirs=$(data_entries | while IFS= read -r n; do removable "$n" || printf '%s, ' "$n"; done)
  if [ -n "$theirs" ] && [ $DATA_OURS = 1 ]; then kept+=("in $DATA: ${theirs%, } (not made by AirVibe; the folder stays with them)")
  elif [ -n "$theirs" ]; then kept+=("in $DATA: ${theirs%, } (this folder was not AirVibe's own, so only the files with AirVibe's own names go; delete a models, cache or python folder yourself if AirVibe made it)"); fi
fi
for d in "$ROOT/engine/.venv" "$ROOT/app/node_modules" "$ROOT/AirVibe.command"; do [ -e "$d" ] && plan+=("$d"); done
models=()
if [ -d "$HF/hub" ] && ! { [ $HF_IN_DATA = 1 ] && [ $DATA_PLANNED = 1 ] && [ $DATA_OURS = 1 ]; }; then  # else it goes with the data folder
  for m in "$HF"/hub/models--Qwen--Qwen3-ASR-* "$HF"/hub/models--FunAudioLLM--Fun-ASR-Nano* "$HF"/hub/models--*--faster-whisper-*; do
    [ -e "$m" ] && models+=("$m")
  done
fi
if [ $MODELS = 1 ]; then plan+=(${models[@]+"${models[@]}"})
elif [ ${#models[@]} -gt 0 ]; then manual+=("speech models in the Hugging Face cache, maybe shared with other tools: ${models[*]} (run again with --models to remove them)"); fi
# uv: --data-dir put its Python and cache in the data folder (they go or stay with it); else they are uv's own, maybe
# shared with other projects. The uv program itself always stays.
uv_exe=$(command -v uv 2>/dev/null || true)
if [ -d "$DATA" ] && { [ -d "$DATA/cache/uv" ] || [ -d "$DATA/python" ]; } && data_is_ours; then
  if [ $DATA_PLANNED = 1 ]; then uv_where="were in the data folder and go with it"; else uv_where="stay in the data folder $DATA"; fi
  [ -n "$uv_exe" ] && manual+=("uv itself stays: $uv_exe (other projects may use it; delete it if nothing else needs it); its Python and cache $uv_where")
else
  manual+=("uv, its Python and its cache stay (other projects may use them): uv cache clean, uv python uninstall --all, then delete ${uv_exe:-~/.local/bin/uv} if nothing else needs it")
fi
manual+=("vibe-N git worktrees made by parallel sessions stay in your repositories: git worktree list, then git worktree remove vibe-N")
[ "$(uname -s)" = Darwin ] && manual+=("the AirVibe app from the .dmg, if you installed it: drag it from /Applications to the Trash")
manual+=("this folder: $ROOT (delete it last)")

# this copy's app and engine when they run now (Electron and the engine's Python, started from this folder): their
# files cannot be removed while they run, so they are stopped first
running=(); stopped=()
while read -r pid cmd; do
  [ "$pid" = "$$" ] && continue
  case "$cmd" in *"$ROOT/"*) running+=("$pid") ;; esac
done < <(ps -axo pid=,args= 2>/dev/null)

echo "AirVibe uninstall$([ $DRY = 1 ] && echo ' (dry run: nothing is changed)')"
for pid in ${running[@]+"${running[@]}"}; do echo "  stop    pid $pid ($(ps -o comm= -p "$pid" 2>/dev/null)), running from this folder"; done
for p in ${plan[@]+"${plan[@]}"}; do
  if [ "$p" = "$DATA" ]; then echo "  remove  AirVibe's files in $p$NAMED$([ $HF_IN_DATA = 1 ] && [ $DATA_OURS = 1 ] && echo ', with its speech model cache')"
  else echo "  remove  $p"; fi
done
for k in ${kept[@]+"${kept[@]}"}; do echo "  keep    $k"; done
for m in "${manual[@]}"; do echo "  manual  $m"; done

if [ $DRY = 0 ] && [ ${#plan[@]} -gt 0 ] && [ $YES = 0 ]; then
  if [ ${#running[@]} -gt 0 ]; then printf 'AirVibe is running: stop it and remove these? [y/N] '; else printf 'Remove these? [y/N] '; fi
  read -r a || a=""
  case "$a" in [yY]*) ;; *) DRY=1; echo "Nothing removed." ;; esac
fi
if [ $DRY = 0 ]; then
  for pid in ${running[@]+"${running[@]}"}; do
    if kill "$pid" 2>/dev/null; then stopped+=("pid $pid"); fi
  done
  for pid in ${running[@]+"${running[@]}"}; do
    for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
    if kill -0 "$pid" 2>/dev/null && ! kill -9 "$pid" 2>/dev/null; then
      failed+=("could not stop pid $pid: quit AirVibe, then run this again")
    fi
  done
  for p in ${plan[@]+"${plan[@]}"}; do
    if [ "$p" = "$DATA" ]; then  # AirVibe's own entries, then the folder only when nothing else is left in it
      ok=1
      while IFS= read -r n; do removable "$n" && { rm -rf -- "$DATA/$n" || ok=0; }; done < <(data_entries)
      if [ $ok = 0 ]; then failed+=("$p"); continue; fi
      if [ -n "$(data_entries)" ]; then removed+=("AirVibe's files in $p"); continue; fi
    fi
    if rm -rf -- "$p"; then removed+=("$p"); else failed+=("$p"); fi
  done
fi

json_list() {  # items...
  local out="[" first=1 s
  for s in "$@"; do
    s=${s//\\/\\\\}; s=${s//\"/\\\"}
    [ $first = 1 ] || out+=", "
    out+="\"$s\""; first=0
  done
  printf '%s]' "$out"
}
would=(); [ $DRY = 1 ] && would=(${plan[@]+"${plan[@]}"})
wstop=(); if [ $DRY = 1 ]; then for pid in ${running[@]+"${running[@]}"}; do wstop+=("pid $pid"); done; fi
printf '%s {"ok": %s, "dry_run": %s, "removed": %s, "stopped": %s, "would_stop": %s, "would_remove": %s, "kept": %s, "manual": %s, "failed": %s}\n' "$MARK" \
  "$([ ${#failed[@]} = 0 ] && echo true || echo false)" "$([ $DRY = 1 ] && echo true || echo false)" \
  "$(json_list ${removed[@]+"${removed[@]}"})" "$(json_list ${stopped[@]+"${stopped[@]}"})" "$(json_list ${wstop[@]+"${wstop[@]}"})" \
  "$(json_list ${would[@]+"${would[@]}"})" "$(json_list ${kept[@]+"${kept[@]}"})" \
  "$(json_list "${manual[@]}")" "$(json_list ${failed[@]+"${failed[@]}"})"
[ ${#failed[@]} = 0 ]
