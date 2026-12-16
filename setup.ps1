<#
.SYNOPSIS
  AirVibe installer for Windows 10/11: checks the machine, installs what is missing, downloads the speech
  model, wires your coding agent and runs `airvibe doctor`.

.DESCRIPTION
  Run it from the repository folder:
      powershell -ExecutionPolicy Bypass -File .\setup.ps1
  It is safe to run again (it skips what is already there). Nothing is installed system-wide except uv
  (a Python manager, into your user profile) and, if you agree, Node.js through winget.

.PARAMETER Agent      claude | codex | gemini | antigravity | dsh | orca | t3code | none | auto (default: the first one
                      found; dsh, billed per use, only when named)
.PARAMETER Languages  the languages you speak, comma-separated (zh,ja,en; mixed = zh,ja,en; default: the configured ones,
                     else the system's language and English)
.PARAMETER Stt        auto (default: from the GPU, the CPU and -Languages) | qwen3_asr_gpu | funasr_nano_gpu | whisper |
                      funasr_nano (CPU) | sense_voice (CPU)
.PARAMETER Keys       the keys to hold: auto (what fits this PC) | keyboard | mouse | pause | one (asked on a first
                      install; `airvibe setup --keys list` shows them)
.PARAMETER DataDir    where settings, learned words, logs and speech models go (default: %LOCALAPPDATA%\AirVibe);
                      given, uv's cache and Python and the Hugging Face cache go there too (unless UV_CACHE_DIR,
                      UV_PYTHON_INSTALL_DIR or HF_HOME are set already), so a nearly full C: drive is not touched
.PARAMETER Port       the engine's local port (default 8770)
.PARAMETER China      use mirrors reachable from mainland China (Python, PyPI, Hugging Face, Electron)
.PARAMETER Workdir    the project folder your agent works in (default: Documents\AirVibe, made on first use)
.PARAMETER NoModel    do not download the speech model now: the engine downloads it when it starts (the overlay
                      shows the progress; voice input waits until it is done)
.PARAMETER NoApp      skip the overlay app (Electron); the engine and `airvibe doctor` still work
.PARAMETER Reinstall  delete engine\.venv first (fixes a broken PyTorch / CUDA install)
.PARAMETER Yes        do not ask before installing uv or Node.js
.PARAMETER NoNodeInstall  never install Node.js here (winget asks for administrator rights); without Node.js the
                      overlay app is skipped
.PARAMETER NoDoctor   skip `airvibe doctor` at the end (install.ps1 runs it itself)
.PARAMETER LauncherOnly  only write "AirVibe.cmd" again (for -DataDir, -Port, -China) and stop

Exit codes: 0 done; 1 a step failed; 3 you must install something first (uv); 4 the speech model did not
download; 6 this machine is not supported. install.ps1 wraps this script for AI agents: the self-test and
a JSON summary.
#>
[CmdletBinding()]
param(
  [ValidateSet('auto', 'claude', 'codex', 'gemini', 'antigravity', 'dsh', 'orca', 't3code', 'none')] [string]$Agent = 'auto',
  [ValidatePattern('^(mixed|[a-z]{2}(-Hant)?(,[a-z]{2}(-Hant)?)*)$')] [string]$Languages = '',
  [ValidateSet('auto', 'qwen3_asr_gpu', 'funasr_nano_gpu', 'whisper', 'funasr_nano', 'sense_voice')] [string]$Stt = 'auto',
  [ValidateSet('', 'auto', 'keyboard', 'mouse', 'pause', 'one')] [string]$Keys = '',
  [string]$DataDir = '',
  [int]$Port = 0,
  [string]$Workdir = '',
  [switch]$China,
  [switch]$NoModel,
  [switch]$NoApp,
  [switch]$Reinstall,
  [switch]$Yes,
  [switch]$NoNodeInstall,
  [switch]$NoDoctor,
  [switch]$LauncherOnly
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Engine = Join-Path $Root 'engine'
$Venv = Join-Path $Engine '.venv'
$Py = Join-Path $Venv 'Scripts\python.exe'
$AirVibe = Join-Path $Venv 'Scripts\airvibe.exe'

function Step($text) { Write-Host ''; Write-Host "== $text" -ForegroundColor Cyan }
function Ok($text) { Write-Host "  ok  $text" -ForegroundColor Green }
function Warn($text) { Write-Host "  !   $text" -ForegroundColor Yellow }
function Fail($text, $fix, [int]$code = 1) {
  Write-Host "  X   $text" -ForegroundColor Red
  if ($fix) { Write-Host "      fix: $fix" -ForegroundColor Red }
  exit $code
}
function Ask($question) {
  if ($Yes) { return $true }
  $a = Read-Host "$question [Y/n]"
  return ($a -eq '' -or $a -match '^[yY]')
}
function Has($name) { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }
function Run($exe, [string[]]$argv, [int]$code = 1) {
  & $exe @argv
  if ($LASTEXITCODE -ne 0) {
    # most steps download (Python, packages, the model): from mainland China the mirrors are the usual fix
    $fix = 'see the lines above; docs\en\troubleshooting.md lists the usual causes'
    if (-not $China) { $fix += '. From mainland China run it again with -China (install.ps1: --china): download mirrors' }
    Fail "$exe $($argv -join ' ') failed (exit $LASTEXITCODE)" $fix $code
  }
}

# ---------------------------------------------------------------- 1. machine
Step 'Checking this machine'
if ($env:OS -ne 'Windows_NT') { Fail 'This installer is for Windows.' 'On macOS / Linux run ./install.sh (see INSTALL_FOR_AI.md).' 6 }
if (-not [Environment]::Is64BitOperatingSystem) { Fail 'A 64-bit Windows is needed.' '' 6 }
Ok ("Windows " + [Environment]::OSVersion.Version)
if ($DataDir) { $env:AIRVIBE_DATA = $DataDir } elseif (-not $env:AIRVIBE_DATA) { $env:AIRVIBE_DATA = Join-Path $env:LOCALAPPDATA 'AirVibe' }
# The data folder is AirVibe's only when it is new or empty, carries the marker airvibe-data.txt, or is an older
# install's (config.toml starting with "# AirVibe settings" and nothing but AirVibe's names next to it). A folder
# of the user's own files (-DataDir D:\AI with its own models and cache) gets an AirVibe folder inside it, else
# AirVibe-data, else the setup stops: uninstalling must never delete the user's files.
$OwnNames = @('runtime', 'python', 'cache', 'models', 'undo', 'vibe_audio', 'sessions', 'modes', 'config.toml',
  'settings.json', 'vibe.json', 'vocabulary.json', 'overlay.json', 'api-token', 'engine-path', 'engine-advice-shown',
  'install-result.json', '.write-test', 'dictation_log.jsonl', 'airvibe-data.txt')
function DataUsable([string]$d) {
  if (-not (Test-Path -LiteralPath $d)) { return $true }
  if (Test-Path -LiteralPath (Join-Path $d 'airvibe-data.txt')) { return $true }
  $items = @(Get-ChildItem -LiteralPath $d -Force -ErrorAction SilentlyContinue)
  if (-not $items.Count) { return $true }
  $cfg = Join-Path $d 'config.toml'
  if (-not (Test-Path -LiteralPath $cfg)) { return $false }
  $first = [string](Get-Content -LiteralPath $cfg -TotalCount 1 -Encoding UTF8)
  $foreign = @($items | Where-Object { -not ($OwnNames -contains $_.Name -or $_.Name -like 'vibe_*.json' -or $_.Name -like '*.log') })
  return $first.StartsWith('# AirVibe settings') -and -not $foreign.Count
}
$asked = $env:AIRVIBE_DATA
$use = @($asked, (Join-Path $asked 'AirVibe'), (Join-Path $asked 'AirVibe-data')) | Where-Object { DataUsable $_ } | Select-Object -First 1
if (-not $use) {
  Fail "The data folder $asked and the AirVibe and AirVibe-data folders inside it already hold other files." 'Run this again with -DataDir set to an empty or new folder (for example D:\AirVibe).' 2
}
if ($use -ne $asked) { Warn "$asked already holds other files: AirVibe's data goes to $use" }
$env:AIRVIBE_DATA = $use
if ($DataDir) { $DataDir = $use }
New-Item -ItemType Directory -Force -Path $env:AIRVIBE_DATA | Out-Null
$mark = Join-Path $env:AIRVIBE_DATA 'airvibe-data.txt'
if (-not (Test-Path -LiteralPath $mark)) {
  [IO.File]::WriteAllText($mark, "AirVibe data folder. Uninstalling AirVibe may delete what AirVibe made in it.`r`n")
}
# only this user and SYSTEM may open the data folder (the API token, the dictation log): a folder outside the user
# profile, such as D:\AirVibe, would otherwise inherit "Authenticated Users: modify" from the drive
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
& icacls $env:AIRVIBE_DATA /inheritance:r /grant:r "*${me}:(OI)(CI)F" '*S-1-5-18:(OI)(CI)F' /Q | Out-Null
if ($LASTEXITCODE -ne 0) { Warn "could not limit who may open $env:AIRVIBE_DATA (icacls exit $LASTEXITCODE); it keeps the drive's permissions" }
Ok "data folder: $env:AIRVIBE_DATA"
$hfHome = ''
if ($DataDir) {  # everything large goes to the chosen folder (often another drive than a full C:)
  if (-not $env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $DataDir 'cache\uv' }
  if (-not $env:UV_PYTHON_INSTALL_DIR) { $env:UV_PYTHON_INSTALL_DIR = Join-Path $DataDir 'python' }
  if (-not $env:HF_HOME) { $env:HF_HOME = Join-Path $DataDir 'cache\huggingface'; $hfHome = $env:HF_HOME }
  Ok "caches: uv $env:UV_CACHE_DIR, Python $env:UV_PYTHON_INSTALL_DIR, models $env:HF_HOME"
}
if ($China) {
  $env:HF_ENDPOINT = 'https://hf-mirror.com'
  $env:UV_DEFAULT_INDEX = 'https://pypi.tuna.tsinghua.edu.cn/simple'
  $env:UV_PYTHON_INSTALL_MIRROR = 'https://registry.npmmirror.com/-/binary/python-build-standalone'
  $env:ELECTRON_MIRROR = 'https://npmmirror.com/mirrors/electron/'
  Ok 'mirrors: hf-mirror.com, Tsinghua PyPI, npmmirror'
}

# "AirVibe.cmd": UTF-8 without a BOM and `chcp 65001` first, so a data folder with Chinese, Japanese or other
# non-ASCII letters (or a Windows account named so) reaches the app as it is; values quoted for spaces and & ^
function Write-Launcher {
  $launcher = Join-Path $Root 'AirVibe.cmd'
  function SetLine($name, $value) { return "set `"$name=$($value.Replace('%', '%%'))`"" }
  $lines = @('@echo off', 'chcp 65001 >nul', 'rem written by setup.ps1 (UTF-8); run it again to change these', (SetLine 'AIRVIBE_DATA' $env:AIRVIBE_DATA))
  if ($Port -gt 0) { $lines += (SetLine 'AIRVIBE_PORT' "$Port") }
  if ($China) { $lines += (SetLine 'HF_ENDPOINT' 'https://hf-mirror.com') }
  if ($hfHome) { $lines += (SetLine 'HF_HOME' $hfHome) }
  $lines += 'cd /d "%~dp0app"'
  # electron.exe itself, a window program: electron.cmd runs it through node.exe, whose console window stays open
  $lines += 'start "" "%~dp0app\node_modules\electron\dist\electron.exe" "%~dp0app"'
  [IO.File]::WriteAllText($launcher, (($lines -join "`r`n") + "`r`n"), (New-Object System.Text.UTF8Encoding($false)))
  Ok "launcher: $launcher"
  # "AirVibe.lnk", the one to double-click: electron.exe with the same settings as arguments (the app reads
  # --airvibe-data= and the rest), so no console window flashes up as with a .cmd; it names this folder, so after a
  # move run "setup.ps1 -LauncherOnly" again (AirVibe.cmd keeps working)
  $quote = { param($v) '"' + ([string]$v).TrimEnd('\') + '"' }
  $argv = @((& $quote (Join-Path $Root 'app')), (& $quote "--airvibe-data=$env:AIRVIBE_DATA"))
  if ($Port -gt 0) { $argv += "--airvibe-port=$Port" }
  if ($China) { $argv += '--hf-endpoint=https://hf-mirror.com' }
  if ($hfHome) { $argv += (& $quote "--hf-home=$hfHome") }
  try {
    $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $Root 'AirVibe.lnk'))
    $lnk.TargetPath = Join-Path $Root 'app\node_modules\electron\dist\electron.exe'
    $lnk.Arguments = $argv -join ' '
    $lnk.WorkingDirectory = Join-Path $Root 'app'
    $icon = Join-Path $Root 'app\build\icon.ico'
    if (Test-Path $icon) { $lnk.IconLocation = $icon }
    $lnk.Description = 'AirVibe'
    $lnk.Save()
    Ok "shortcut: $(Join-Path $Root 'AirVibe.lnk')"
  } catch { Warn "no shortcut ($($_.Exception.Message)): start AirVibe with AirVibe.cmd" }
  # "start with Windows" (the tray's switch): an entry that starts this copy gets the same arguments as the shortcut,
  # so one written by an older version, or with another data folder or port, starts this install
  $runKey = if ($env:AIRVIBE_RUN_KEY) { $env:AIRVIBE_RUN_KEY } else { 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' }  # tests: their own key
  try {
    $exe = Join-Path $Root 'app\node_modules\electron\dist\electron.exe'
    foreach ($p in (Get-ItemProperty -Path $runKey -ErrorAction Stop).PSObject.Properties) {
      if ($p.Name -like 'PS*' -or ([string]$p.Value).IndexOf($exe, [StringComparison]::OrdinalIgnoreCase) -lt 0) { continue }
      Set-ItemProperty -Path $runKey -Name $p.Name -Value "$(& $quote $exe) $($argv -join ' ')"
      Ok "start with Windows: '$($p.Name)' starts this install"
    }
  } catch { }  # no such key: nothing starts with Windows
}
if ($LauncherOnly) { Write-Launcher; exit 0 }

$gpu = $null
if (Has 'nvidia-smi') {
  try {
    $line = (& nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1)
    if ($line) {
      $parts = $line.Split(',')
      $head = (& nvidia-smi 2>$null) -join "`n"
      $cuda = ''
      if ($head -match 'CUDA (?:UMD |Driver )?Version:\s*([\d.]+)') { $cuda = $Matches[1] }
      $gpu = [pscustomobject]@{ Name = $parts[0].Trim(); VramGb = [math]::Round([double]$parts[1].Trim() / 1024, 1); Cuda = $cuda }
    }
  } catch { $gpu = $null }
}
if ($gpu) { Ok "GPU: $($gpu.Name), $($gpu.VramGb) GB, CUDA $($gpu.Cuda)" } else { Warn 'no NVIDIA GPU found: AirVibe will use a CPU speech model' }
$newConfig = -not (Test-Path (Join-Path $env:AIRVIBE_DATA 'config.toml'))

# ---------------------------------------------------------------- 2. uv and Python
Step 'Python (through uv)'
if (-not (Has 'uv')) {
  $uvBin = Join-Path $env:USERPROFILE '.local\bin'
  if (Test-Path (Join-Path $uvBin 'uv.exe')) { $env:Path = "$uvBin;$env:Path" }
}
if (-not (Has 'uv')) {
  if (-not (Ask 'uv (a small Python manager from astral.sh) is not installed. Install it into your user profile?')) {
    Fail 'uv is needed.' 'Install it: https://docs.astral.sh/uv/getting-started/installation/ and run this again.' 3
  }
  if ($China) {
    Warn 'installing uv from PyPI (the astral.sh script downloads from GitHub)'
    if (Has 'py') { & py -m pip install --user uv -i $env:UV_DEFAULT_INDEX } elseif (Has 'python') { & python -m pip install --user uv -i $env:UV_DEFAULT_INDEX } else { Fail 'No Python to install uv with.' 'Install uv by hand: https://docs.astral.sh/uv/' }
  } else {
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
  }
  $env:Path = (Join-Path $env:USERPROFILE '.local\bin') + ';' + $env:Path
  if (-not (Has 'uv')) { Fail 'uv was installed but is not on PATH yet.' 'Open a new PowerShell window and run setup.ps1 again.' 3 }
}
Ok ((& uv --version) -join ' ')

if ($Reinstall -and (Test-Path $Venv)) { Remove-Item -Recurse -Force $Venv; Ok 'removed the old engine\.venv' }
if (-not (Test-Path $Py)) { Run 'uv' @('venv', $Venv, '--python', '3.12') }
Ok "Python: $((& $Py --version) -join ' ')"

# ---------------------------------------------------------------- 3. packages
Step 'Engine packages'
# a package folder that an update renamed or removed keeps only its compiled files (__pycache__, not in git): it goes
foreach ($d in @(Get-ChildItem -LiteralPath $Engine -Directory -Force | Where-Object { $_.FullName -ne $Venv })) {
  $left = @(Get-ChildItem -LiteralPath $d.FullName -Recurse -File -Force)
  if ($left.Count -and -not @($left | Where-Object { $_.Extension -ne '.pyc' }).Count) {
    Remove-Item -LiteralPath $d.FullName -Recurse -Force; Ok "removed what an older version left: $($d.FullName)"
  }
}
Run 'uv' @('pip', 'install', '--python', $Py, '-e', "$Engine[win,llm,api,cpu,tts]")
# the engine itself says which speech model fits this PC and what it needs (airvibe.models: one table for
# the installer, `airvibe setup` and `airvibe doctor`)
$langArgs = @(); if ($Languages) { $langArgs = @('--languages', $Languages) }
$recJson = (& $AirVibe setup --recommend --stt $Stt @langArgs) -join ''
if ($LASTEXITCODE -ne 0 -or -not $recJson) { Fail 'airvibe setup --recommend failed.' 'see the lines above' }
$rec = $recJson | ConvertFrom-Json
$Stt = $rec.engine
if (-not $rec.supported) { Fail $rec.why 'AirVibe needs a computer with more RAM (README: Computer requirements).' 6 }
Ok "speech engine: $Stt, tier $($rec.tier)"
Write-Host "      $($rec.why)"
if ($rec.torch) {
  if (-not $gpu) { Fail "$Stt needs an NVIDIA GPU." 'Run again with -Stt auto (a CPU model is picked).' }
  $torchIndex = $rec.torch_index
  Step "PyTorch with CUDA ($torchIndex) and the $Stt packages: about 3 GB, a few minutes"
  # torch first, from the CUDA index alone: given both indexes, uv prefers the extra one and PyPI's Windows
  # torch is a CPU build. The engine's package then finds torch installed and keeps it.
  Run 'uv' @('pip', 'install', '--python', $Py, 'torch', '--index-url', "https://download.pytorch.org/whl/$torchIndex")
  Run 'uv' @('pip', 'install', '--python', $Py, '-e', "$Engine[$($rec.extra)]")
  $cudaOk = (& $Py -c "import torch;print(torch.cuda.is_available())") -join ''
  if ($cudaOk -ne 'True') { Fail 'PyTorch was installed but sees no CUDA GPU.' 'Update the NVIDIA driver, then run: .\setup.ps1 -Reinstall' }
  Ok 'PyTorch sees the GPU'
} elseif ($rec.extra -eq 'gpu' -or $rec.extra -eq 'whisper') {  # Whisper: faster-whisper (and CUDA's libraries)
  Run 'uv' @('pip', 'install', '--python', $Py, '-e', "$Engine[$($rec.extra)]")
}

# ---------------------------------------------------------------- 4. config, model, agent
Step 'Settings and speech model'
$setupArgs = @('setup', '--stt', $Stt) + $langArgs
if ($Port -gt 0) { $setupArgs += @('--port', "$Port") }
if ($NoModel) { $setupArgs += '--no-download' } else { $setupArgs += '--download' }
# the keys to hold: asked once, on a first install (a later run keeps yours unless -Keys is given)
if (-not $Keys -and $newConfig) {
  $Keys = 'auto'
  if (-not $Yes) {
    & $AirVibe setup --keys list
    $a = Read-Host 'Which keys? [1-4, Enter = the recommended one]'
    $Keys = switch ($a.Trim()) { '1' { 'keyboard' } '2' { 'mouse' } '3' { 'pause' } '4' { 'one' } default { 'auto' } }
  }
}
if ($Keys) { $setupArgs += @('--keys', $Keys) }
Run $AirVibe $setupArgs 4

$agentAsked = $Agent
if ($Agent -eq 'auto') {
  $Agent = 'none'
  foreach ($a in @(@('orca', 'orca'), @('claude', 'claude'), @('codex', 'codex'), @('t3code', 't3'), @('gemini', 'gemini'))) {
    if (Has $a[1]) { $Agent = $a[0]; break }
  }
  Ok "agent found: $Agent"
}
if ($Agent -ne 'none') {
  Step "Wiring $Agent"
  $agentArgs = @('setup', '--agent', $Agent)
  if ($Workdir) { $agentArgs += @('--workdir', $Workdir) }
  & $AirVibe @agentArgs
  if ($LASTEXITCODE -ne 0) { Warn "$Agent needs one more step (above); run this again afterwards, or: engine\.venv\Scripts\airvibe setup --agent $Agent" }
} elseif ($agentAsked -eq 'auto') {
  Warn 'no coding agent found. Install one (README: Quick start), then: engine\.venv\Scripts\airvibe setup --agent <name>'
}

# ---------------------------------------------------------------- 5. overlay app
if (-not $NoApp) {
  Step 'Overlay app (Electron)'
  if (-not (Has 'node')) {
    if ((Has 'winget') -and -not $NoNodeInstall -and (Ask 'Node.js is not installed. Install Node.js LTS with winget (it asks for administrator rights)?')) {
      & winget install --id OpenJS.NodeJS.LTS -e --accept-source-agreements --accept-package-agreements
      $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    }
  }
  if (-not (Has 'node')) {
    Warn 'Node.js 18+ is needed for the overlay: https://nodejs.org (LTS), then run this again. The engine works without it.'
  } else {
    $nodeMajor = [int]((& node --version).TrimStart('v').Split('.')[0])
    if ($nodeMajor -lt 18) { Warn "Node.js $nodeMajor is too old for Electron: install the LTS from https://nodejs.org" }
    else {
      # Electron's download (about 140 MB) is cached in the data folder, not in %LOCALAPPDATA%\electron, so the
      # uninstall removes it with the data folder
      if (-not $env:electron_config_cache) { $env:electron_config_cache = Join-Path $env:AIRVIBE_DATA 'cache\electron' }
      Push-Location (Join-Path $Root 'app')
      try { & npm ci --no-audit --no-fund; if ($LASTEXITCODE -ne 0) { Warn 'npm ci failed: see docs\en\troubleshooting.md (Electron download)' } else { Ok 'Electron installed' } }
      finally { Pop-Location }
    }
  }
}

# ---------------------------------------------------------------- 6. launcher
Write-Launcher

# ---------------------------------------------------------------- 7. doctor
if ($NoDoctor) { exit 0 }
Step 'airvibe doctor'
$doctorArgs = @('doctor')
if ($Port -gt 0) { $doctorArgs += @('--port', "$Port") }
& $AirVibe @doctorArgs
Write-Host ''
Write-Host 'Start AirVibe: double-click the "AirVibe" shortcut in this folder (or AirVibe.cmd).' -ForegroundColor Cyan
Write-Host "Data folder: $env:AIRVIBE_DATA" -ForegroundColor Cyan
$shown = $null
try { $shown = ((& $AirVibe setup --show) -join '') | ConvertFrom-Json } catch { }
$keyName = @{ ctrl_r = 'Right Ctrl'; shift_r = 'Right Shift'; alt_r = 'Right Alt'; pause = 'Pause'; f13 = 'F13'; f14 = 'F14'; f15 = 'F15' }
function KeyText($k) { if ($keyName.ContainsKey($k)) { return $keyName[$k] } else { return $k } }
if ($shown -and $shown.ptt_key) {
  $talk = KeyText $shown.ptt_key
  if ($shown.dictate_key) { $line = "Your keys: hold $talk to talk to your agent; hold $(KeyText $shown.dictate_key) to dictate into any window." }
  else { $line = "Your keys: hold $talk to talk to your agent. To dictate, start with `"type`" (or the same word in your language; a colon is not needed), or give dictation a key of its own, quicker when you dictate often: a mouse side button set to send F14 (engine\.venv\Scripts\airvibe config set vibe.dictate_key f14), the Pause key (... pause), or one picked in the settings window (Hotkeys). No dictation key is the usual set-up with a Chinese input method, where Shift switches between Chinese and English." }
  Write-Host $line -ForegroundColor Cyan
}
Write-Host 'Change the keys in the settings window (Hotkeys), or: engine\.venv\Scripts\airvibe setup --keys list' -ForegroundColor Cyan
exit 0  # doctor's findings are advice; the install itself succeeded
