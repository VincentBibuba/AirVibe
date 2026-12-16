<#
.SYNOPSIS
  AirVibe install for AI agents and scripts (Windows 10/11). Safe to run again.

.DESCRIPTION
  Wraps setup.ps1 (the installer people run) with what an agent needs: no questions with --yes, the speech
  engine and the coding agent chosen by flag or detected, `airvibe doctor`, a self-test (the engine starts and
  answers /health; the speech model transcribes a bundled clip; no microphone, no key press), clear exit codes,
  and one last line:  AIRVIBE_INSTALL_RESULT {json}
  INSTALL_FOR_AI.md is the procedure around it.

      powershell -ExecutionPolicy Bypass -File .\install.ps1 --yes --dry-run
      powershell -ExecutionPolicy Bypass -File .\install.ps1 --yes --engine auto --backend auto --data-dir D:\AirVibe

  Flags (also as -Name value or --name=value; the same names as install.sh):
    --yes               ask nothing: installs uv (user profile, no administrator rights) when it is missing.
                        Never installs Node.js or Git, never signs in, never asks for administrator rights.
    --dry-run           print the machine and the plan (engine, agent, disk space), change nothing
    --engine NAME       auto (default) | qwen3_asr_gpu | funasr_nano_gpu | whisper | funasr_nano | sense_voice
    --languages L       the languages the user speaks, comma-separated: zh, zh-Hant, ja, en, ko, es, fr, de, pt, ru,
                        ar, hi, id, vi, th, it, tr (one: that language's best engine; two or more: speech that
                        switches language); mixed = zh,ja,en. Default: the system's language and English
    --backend NAME      auto (default: the first agent installed and signed in) | none | claude | codex | gemini |
                        antigravity | dsh | orca | t3code (dsh is billed per use: only when named)
    --workdir PATH      the project folder the agent works in
    --keys NAME         auto | keyboard | mouse | pause | one (default: what fits this PC, on a first install)
    --data-dir PATH     settings, models and caches (uv, Python, Hugging Face) go here; use it when C: is low
    --port N            the engine's port (default 8770)
    --china             mirrors reachable from mainland China
    --no-model          do not download the speech model now (the self-test is skipped too)
    --no-app            skip the overlay app (Electron)
    --install-node      allow installing Node.js LTS with winget (asks for administrator rights: ask the user)
    --no-selftest       skip the self-test
    --reinstall         rebuild engine\.venv (a broken PyTorch / CUDA install)

  Exit codes: 0 installed and the self-test passed; 1 a step failed; 2 bad flags; 3 the user must install
  something first; 4 the speech model did not download; 5 installed, but the self-test failed; 6 this machine
  is not supported.
#>
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Engine = Join-Path $Root 'engine'
$VenvPy = Join-Path $Engine '.venv\Scripts\python.exe'
$AirVibe = Join-Path $Engine '.venv\Scripts\airvibe.exe'
$Mark = 'AIRVIBE_INSTALL_RESULT'

function Has($name) { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }

# a summary without Python (bad flags, or nothing to run the report with yet)
function Bare([int]$code, [string]$stage, [string]$err, [string]$fix) {
  $tools = [ordered]@{}
  foreach ($t in 'git', 'uv', 'node', 'winget', 'py') { $c = Get-Command $t -ErrorAction SilentlyContinue; if ($c) { $tools[$t] = $c.Source } }
  $r = [ordered]@{ ok = ($code -eq 0); code = $code; stage = $stage; error = $err; fix = $fix; repo = $Root; machine = [ordered]@{ os = 'windows'; tools = $tools } }
  Write-Output "$Mark $($r | ConvertTo-Json -Compress -Depth 5)"
  exit $code
}

# ---------------------------------------------------------------- flags
$o = [ordered]@{ yes = $false; dryrun = $false; engine = 'auto'; languages = ''; backend = 'auto'; workdir = ''; keys = '';
  datadir = ''; port = 0; china = $false; nomodel = $false; noapp = $false; installnode = $false; noselftest = $false;
  reinstall = $false; help = $false }
$switches = 'yes', 'dryrun', 'china', 'nomodel', 'noapp', 'installnode', 'noselftest', 'reinstall', 'help'
$choices = @{ engine = 'auto', 'qwen3_asr_gpu', 'funasr_nano_gpu', 'whisper', 'funasr_nano', 'sense_voice';
  backend = 'auto', 'none', 'claude', 'codex', 'gemini', 'antigravity', 'dsh', 'orca', 't3code';
  keys = 'auto', 'keyboard', 'mouse', 'pause', 'one' }
$argv = @($args)
for ($i = 0; $i -lt $argv.Count; $i++) {
  $a = [string]$argv[$i]
  if ($a -notmatch '^--?([A-Za-z][A-Za-z-]*)(?:=(.*))?$') { Bare 2 'flags' "unexpected argument: $a" 'see the flags at the top of install.ps1' }
  $name = $Matches[1].ToLower().Replace('-', ''); $value = $Matches[2]
  if ($name -eq 'h') { $name = 'help' }
  if (-not $o.Contains($name)) { Bare 2 'flags' "unknown flag: $a" 'see the flags at the top of install.ps1' }
  if ($switches -contains $name) { $o[$name] = $true; continue }
  if ($null -eq $value) {
    if ($i + 1 -ge $argv.Count) { Bare 2 'flags' "$a needs a value" '' }
    $i++; $value = [string]$argv[$i]
  }
  if ($choices.ContainsKey($name) -and $choices[$name] -notcontains $value) {
    Bare 2 'flags' "$a must be one of: $($choices[$name] -join ', ')" ''
  }
  if ($name -eq 'languages' -and $value -cnotmatch '^(mixed|[a-z]{2}(-Hant)?(,[a-z]{2}(-Hant)?)*)$') {
    Bare 2 'flags' "$a must be mixed or language codes separated by commas (zh,ja,en)" ''
  }
  if ($name -eq 'port') { $o.port = [int]$value } else { $o[$name] = $value }
}
if ($o.help) { Get-Help $MyInvocation.MyCommand.Path -Detailed; exit 0 }
if ($env:OS -ne 'Windows_NT') { Bare 6 'machine' 'install.ps1 is for Windows' 'run ./install.sh on macOS or Linux' }
if ($o.datadir) { $env:AIRVIBE_DATA = $o.datadir }
if ($o.port -gt 0) { $env:AIRVIBE_PORT = "$($o.port)" }

# python -m airvibe.install_report: with the engine's own Python, else any Python 3.11+ that is already there
# (the module needs only the standard library); never downloads one
function Report([int]$code, [string]$stage, [string[]]$extra) {
  $argv2 = @('-m', 'airvibe.install_report', '--code', "$code", '--stage', $stage, '--engine', $o.engine, '--repo', $Root) + $extra
  if ($o.languages) { $argv2 += @('--languages', $o.languages) }
  Push-Location $Engine
  try {
    if ($env:AIRVIBE_REPORT_PYTHON) { & $env:AIRVIBE_REPORT_PYTHON @argv2 }  # tests: the Python that runs them
    elseif (Test-Path $VenvPy) { & $VenvPy @argv2 }
    elseif (Has 'uv') {
      # uv without a Python 3.11 to 3.13 (a dry run downloads nothing): a result of its own, not a failed summary
      $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'  # PS 5.1: stderr of a program is an error
      & uv python find '>=3.11,<3.14' *> $null
      $ErrorActionPreference = $eap
      if ($LASTEXITCODE -ne 0) {
        Pop-Location
        Bare 3 'python' 'uv found no Python 3.11 to 3.13 to describe this machine with (a dry run downloads nothing)' 'run the install without --dry-run: it brings Python 3.12 through uv into the user profile (INSTALL_FOR_AI.md step 3)'
      }
      & uv run -q --no-project --no-python-downloads --python '>=3.11,<3.14' python @argv2
    }
    elseif (Has 'py') { & py -3 @argv2 }
    else { Pop-Location; Bare $code $stage 'no Python yet to write the full summary' 'install uv: https://docs.astral.sh/uv/' }
    $rc = $LASTEXITCODE
  } finally { Pop-Location }
  if ($rc -ne 0 -and $rc -ne $code -and $rc -ne 5 -and $rc -ne 6) {
    $fc = $code; if ($fc -eq 0) { $fc = 1 }  # never ok:true without the summary
    Bare $fc $stage "the summary itself failed (exit $rc)" 'run the same command again; if it fails again, report the lines above'
  }
  exit $rc
}

# ---------------------------------------------------------------- dry run: nothing is changed
if ($o.dryrun) { Report 0 'plan' @('--dry-run', '--backend', $o.backend) }

# ---------------------------------------------------------------- install (setup.ps1, without its questions)
$sp = @{ Stt = $o.engine; Agent = 'none'; NoDoctor = $true }
if ($o.languages) { $sp.Languages = $o.languages }
if ($o.yes) { $sp.Yes = $true }
if (-not $o.installnode) { $sp.NoNodeInstall = $true }
if ($o.keys) { $sp.Keys = $o.keys }
if ($o.datadir) { $sp.DataDir = $o.datadir }
if ($o.port -gt 0) { $sp.Port = $o.port }
if ($o.workdir) { $sp.Workdir = $o.workdir }
foreach ($k in 'china', 'nomodel', 'noapp', 'reinstall') { if ($o[$k]) { $sp[@{ china = 'China'; nomodel = 'NoModel'; noapp = 'NoApp'; reinstall = 'Reinstall' }[$k]] = $true } }
try {
  & (Join-Path $Root 'setup.ps1') @sp
  $code = $LASTEXITCODE
} catch {
  Write-Host "  X   $($_.Exception.Message)" -ForegroundColor Red
  $code = 1
}
if ($code -eq 2) {  # setup.ps1 found no folder for the data that is not the user's own
  Bare 2 'data' "the data folder $env:AIRVIBE_DATA and the AirVibe and AirVibe-data folders inside it already hold other files" 'run it again with --data-dir set to an empty or new folder'
}
if ($code -ne 0) {
  $stage = @{ 3 = 'prerequisites'; 4 = 'model'; 6 = 'machine' }[$code]
  if (-not $stage) { $stage = 'setup' }
  if (Test-Path $VenvPy) { Report $code $stage @('--no-selftest') }
  Bare $code $stage 'setup.ps1 failed: see the lines above' 'docs\en\troubleshooting.md'
}

# ---------------------------------------------------------------- the coding agent
$backend = $o.backend
if ($backend -eq 'auto') {
  $rec = ((& $AirVibe setup --recommend) -join '') | ConvertFrom-Json
  $backend = $rec.agent
  Write-Host "  ok  agent found: $backend" -ForegroundColor Green
}
$status = 'none'; $note = ''
if ($backend -ne 'none') {
  $agentArgs = @('setup', '--agent', $backend)
  if ($o.workdir) { $agentArgs += @('--workdir', $o.workdir) }
  $lines = @(& $AirVibe @agentArgs)
  $lines | ForEach-Object { Write-Host "      $_" }
  if ($LASTEXITCODE -eq 0) { $status = 'ready' } else { $status = 'needs_user'; $note = ($lines | Select-Object -Last 4) -join ' | ' }
}

# ---------------------------------------------------------------- the overlay app
if (Test-Path (Join-Path $Root 'app\node_modules\electron')) { $app = 'installed' }
elseif ($o.noapp) { $app = 'skipped (--no-app)' }
elseif (-not (Has 'node')) { $app = 'skipped: Node.js is not installed (ask the user; then run again with --install-node, or install Node.js LTS from https://nodejs.org)' }
else { $app = 'failed: npm ci (see the lines above; docs\en\troubleshooting.md, Electron download)' }
$launcher = Join-Path $Root 'AirVibe.cmd'
if (-not (Test-Path $launcher)) { $launcher = '' }

# Windows PowerShell drops empty arguments to a program and mangles double quotes inside one: neither is passed
$extra = @('--backend', $backend, '--backend-status', $status, '--app', $app.Replace('"', "'"))
if ($note) { $extra += @('--backend-note', $note.Replace('"', "'")) }
if ($launcher) { $extra += @('--launcher', $launcher) }
if ($o.noselftest -or $o.nomodel) { $extra += '--no-selftest' }
Write-Host ''
Write-Host '== airvibe doctor and the self-test' -ForegroundColor Cyan
Report 0 'done' $extra
