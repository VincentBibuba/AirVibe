<#
.SYNOPSIS
  Remove AirVibe from this Windows computer: what the installer and the app put outside this folder.

.DESCRIPTION
      powershell -ExecutionPolicy Bypass -File .\uninstall.ps1 --dry-run     # list what would go; change nothing
      powershell -ExecutionPolicy Bypass -File .\uninstall.ps1 --yes         # remove it without asking

  Removes: the AirVibe skill it installed for Claude Code (~\.claude\skills\airvibe) and for Codex / Gemini CLI
  (~\.agents\skills\airvibe), only when AirVibe installed them; the "start with Windows" entry of this copy; the app's
  own folder (%APPDATA%\airvibe); what AirVibe made in its data folder (settings, learned words, the dictation
  log, CPU speech models, Electron's download cache; --data-dir, else the one AirVibe.cmd names (setup -DataDir,
  which also put uv's cache, Python and the speech model cache there), else AIRVIBE_DATA, else
  %LOCALAPPDATA%\AirVibe), then that folder if nothing else is in it (a file of yours there stays);
  engine\.venv and app\node_modules in this folder.
  With --models also the GPU speech models in the Hugging Face cache (Qwen3-ASR, Fun-ASR-Nano, faster-whisper).

  When this copy's app or engine is running (a program under this folder), it is stopped first: the question says so,
  and --yes stops it without asking (--dry-run only lists it).

  Lists but never removes: uv, and its Python and cache when they are not in the data folder (other projects may
  use them), the vibe-N git worktrees that parallel sessions made inside your own repositories, and this folder
  itself (delete it last).

  Flags: --yes, --dry-run, --keep-data (keep the data folder), --models, --data-dir PATH.
  Exit codes: 0 done (or nothing to do); 1 something could not be removed; 2 bad flags. The last line is
  AIRVIBE_UNINSTALL_RESULT {json} with removed, kept and manual (what is left to you).
#>
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Mark = 'AIRVIBE_UNINSTALL_RESULT'
$o = @{ yes = $false; dryrun = $false; keepdata = $false; models = $false; datadir = '' }
$argv = @($args)
for ($i = 0; $i -lt $argv.Count; $i++) {
  $a = [string]$argv[$i]
  if ($a -notmatch '^--?([A-Za-z][A-Za-z-]*)(?:=(.*))?$') { Write-Output "$Mark {`"ok`":false,`"error`":`"unexpected argument`"}"; exit 2 }
  $name = $Matches[1].ToLower().Replace('-', ''); $value = $Matches[2]
  if (-not $o.ContainsKey($name)) { Write-Output "$Mark {`"ok`":false,`"error`":`"unknown flag: $a`"}"; exit 2 }
  if ($name -eq 'datadir') {
    if ($null -eq $value) { $i++; $value = [string]$argv[$i] }
    $o.datadir = $value
  } else { $o[$name] = $true }
}

function UserDir([string]$var, [string]$fallback) {
  $v = [Environment]::GetEnvironmentVariable($var)
  if ($v) { return $v } else { return $fallback }
}
$UserHome = UserDir 'USERPROFILE' $HOME
# what setup.ps1 wrote into this copy's launcher (-DataDir: the data folder, and the model cache it made there)
function LauncherValue([string]$name) {  # a regular expression
  $cmd = Join-Path $Root 'AirVibe.cmd'
  if (-not (Test-Path -LiteralPath $cmd)) { return '' }
  foreach ($line in [IO.File]::ReadAllLines($cmd, (New-Object System.Text.UTF8Encoding($false)))) {
    if ($line -match ('^set "' + $name + '=(.*)"$')) { return $Matches[1].Replace('%%', '%') }
  }
  return ''
}
$LauncherData = LauncherValue '[A-Z]+_DATA'  # the variable's first word is the product's name, which may be an older one
$LauncherHf = LauncherValue 'HF_HOME'
$Data = $o.datadir
if (-not $Data) { $Data = $LauncherData }
if (-not $Data) { $Data = $env:AIRVIBE_DATA }
if (-not $Data) { $Data = Join-Path (UserDir 'LOCALAPPDATA' (Join-Path $UserHome 'AppData\Local')) 'AirVibe' }
$AppData = Join-Path (UserDir 'APPDATA' (Join-Path $UserHome 'AppData\Roaming')) 'airvibe'
$Hf = $env:HF_HOME
if ($LauncherHf) { $Hf = $LauncherHf }
if (-not $Hf) { $Hf = Join-Path $UserHome '.cache\huggingface' }
$named = ''  # said next to the data folder when the launcher named it
if ($LauncherData -and $Data -eq $LauncherData) { $named = ' (named in AirVibe.cmd)' }
$hfInData = ($Hf.TrimEnd('\') + '\').StartsWith($Data.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)

# What AirVibe makes in its data folder (setup, engine, app; the Windows installer's list, kvDeleteOwn). Names only
# AirVibe uses go from any data folder; generic ones (models, cache, python, *.log) only from a folder that is
# AirVibe's: it carries the marker airvibe-data.txt (setup.ps1 and the installer write it), or it is an older
# install's (config.toml starting with "# AirVibe settings" and nothing but these names next to it). A data folder
# that was the user's own folder keeps everything else; the folder goes only when that left it empty.
$FixedNames = @('api-token', 'engine-path', 'dictation_log.jsonl', 'setup.log', 'install-result.json')
$GenericNames = @('runtime', 'python', 'cache', 'models', 'undo', 'vibe_audio', 'sessions', 'modes', 'config.toml',
  'settings.json', 'vibe.json', 'vocabulary.json', 'overlay.json', 'engine-advice-shown', '.write-test', 'airvibe-data.txt')
function IsFixed([string]$name) { return ($FixedNames -contains $name) -or ($name -like 'vibe_*.json') -or ($name -like 'engine.log*') }
function IsOwn([string]$name) { return (IsFixed $name) -or ($GenericNames -contains $name) -or ($name -like '*.log') }
function DataEntries { return @(Get-ChildItem -LiteralPath $Data -Force -ErrorAction SilentlyContinue) }
function DataIsOurs {
  if (Test-Path -LiteralPath (Join-Path $Data 'airvibe-data.txt')) { return $true }
  $cfg = Join-Path $Data 'config.toml'
  if (-not (Test-Path -LiteralPath $cfg)) { return $false }
  $first = [string](Get-Content -LiteralPath $cfg -TotalCount 1 -Encoding UTF8)
  return $first.StartsWith('# AirVibe settings') -and -not @(DataEntries | Where-Object { -not (IsOwn $_.Name) }).Count
}
function Removable([string]$name) { if ($dataOurs) { return IsOwn $name } else { return IsFixed $name } }
# a full folder path ("X:\folder", "\\server\share\..."), never a drive's root, "X:" or "X:folder"
$dataFull = ($Data -match '^[A-Za-z]:[\\/]+[^\\/]') -or ($Data -match '^\\\\[^\\]+\\[^\\]+')

$removed = New-Object System.Collections.ArrayList
$kept = New-Object System.Collections.ArrayList
$manual = New-Object System.Collections.ArrayList
$failed = New-Object System.Collections.ArrayList
$plan = New-Object System.Collections.ArrayList   # paths to remove

foreach ($skill in @((Join-Path $UserHome '.claude\skills\airvibe'), (Join-Path $UserHome '.agents\skills\airvibe'))) {
  if (Test-Path (Join-Path $skill '.installed-by-airvibe')) { [void]$plan.Add($skill) }
  elseif (Test-Path $skill) { [void]$kept.Add("$skill (a skill AirVibe did not install)") }
}
if (Test-Path $AppData) { [void]$plan.Add($AppData) }
if ($o.keepdata) {
  if (Test-Path $Data) {
    [void]$kept.Add("$Data$named (--keep-data)")
    if ($named) { [void]$manual.Add("the data folder named in AirVibe.cmd stays: $Data (settings, logs, speech models and, from setup -DataDir, uv's cache and Python); delete it when you no longer need it") }
  }
}
elseif (-not $dataFull) { if ($Data) { [void]$kept.Add("$Data (not a full folder path: nothing is removed there)") } }
elseif (Test-Path -LiteralPath $Data) {
  [void]$plan.Add($Data)
  $dataOurs = DataIsOurs
  $theirs = @(DataEntries | Where-Object { -not (Removable $_.Name) } | ForEach-Object { $_.Name })
  if ($theirs.Count -and $dataOurs) { [void]$kept.Add("in $Data`: $($theirs -join ', ') (not made by AirVibe; the folder stays with them)") }
  elseif ($theirs.Count) { [void]$kept.Add("in $Data`: $($theirs -join ', ') (this folder was not AirVibe's own, so only the files with AirVibe's own names go; delete a models, cache or python folder yourself if AirVibe made it)") }
}
foreach ($d in @((Join-Path $Root 'engine\.venv'), (Join-Path $Root 'app\node_modules'))) { if (Test-Path $d) { [void]$plan.Add($d) } }
$hfModels = @()
if (Test-Path (Join-Path $Hf 'hub')) {
  $hfModels = @(Get-ChildItem (Join-Path $Hf 'hub') -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^models--(Qwen--Qwen3-ASR-|FunAudioLLM--Fun-ASR-Nano|.+--faster-whisper-)' } | ForEach-Object { $_.FullName })
}
if ($hfInData -and $plan.Contains($Data) -and $dataOurs) { $hfModels = @() }  # the model cache goes with the data folder
if ($o.models) { foreach ($m in $hfModels) { [void]$plan.Add($m) } }
elseif ($hfModels.Count) { [void]$manual.Add("speech models in the Hugging Face cache, maybe shared with other tools: $($hfModels -join ', ') (run again with --models to remove them)") }

# "start with Windows": the Run entry that starts this copy of the app
$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$runValues = @()
if (-not $env:AIRVIBE_UNINSTALL_NO_REGISTRY) {
  try {
    $props = Get-ItemProperty -Path $runKey -ErrorAction Stop
    foreach ($p in $props.PSObject.Properties) {
      if ($p.Name -notlike 'PS*' -and ([string]$p.Value).IndexOf($Root, [StringComparison]::OrdinalIgnoreCase) -ge 0) { $runValues += $p.Name }
    }
  } catch { }
}

# uv: setup -DataDir put its Python and cache in the data folder (they go or stay with it); else they are uv's own,
# maybe shared with other projects. uv.exe itself always stays.
$uvExe = [string](Get-Command uv -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source)
$uvInData = $dataFull -and (Test-Path -LiteralPath $Data) -and (DataIsOurs) -and
  ((Test-Path -LiteralPath (Join-Path $Data 'cache\uv')) -or (Test-Path -LiteralPath (Join-Path $Data 'python')))
if ($uvInData) {
  $uvWhere = if ($plan.Contains($Data)) { 'were in the data folder and go with it' } else { "stay in the data folder $Data" }
  if ($uvExe) { [void]$manual.Add("uv itself stays: $uvExe (other projects may use it; delete it if nothing else needs it); its Python and cache $uvWhere") }
} else {
  $uvPath = if ($uvExe) { $uvExe } else { '~\.local\bin\uv.exe' }
  [void]$manual.Add("uv, its Python and its cache stay (other projects may use them): ``uv cache clean``, ``uv python uninstall --all``, then delete $uvPath if nothing else needs it")
}
[void]$manual.Add('vibe-N git worktrees made by parallel sessions stay in your repositories: `git worktree list`, then `git worktree remove vibe-N`')
[void]$manual.Add("this folder: $Root (delete it last, after this script ends)")

# this copy's app and engine when they run now (electron.exe, its python.exe or airvibe.exe, all under this folder): their
# files cannot be removed while they run, so they are stopped first
$running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
  $exe = $_.Path  # read once: a process that ends in between has no path any more
  $_.Id -ne $PID -and $exe -and $exe.StartsWith($Root.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase) })
$stopped = New-Object System.Collections.ArrayList

Write-Host "AirVibe uninstall$(if ($o.dryrun) { ' (dry run: nothing is changed)' })"
foreach ($q in $running) { Write-Host "  stop    $($q.Name) (pid $($q.Id)), running from this folder" }
foreach ($p in $plan) { Write-Host "  remove  $(if ($p -eq $Data) { "AirVibe's files in $p" + $named + $(if ($hfInData -and $dataOurs) { ', with its speech model cache' }) } else { $p })" }
foreach ($v in $runValues) { Write-Host "  remove  start-with-Windows entry '$v'" }
foreach ($k in $kept) { Write-Host "  keep    $k" }
foreach ($m in $manual) { Write-Host "  manual  $m" }

if (-not $o.dryrun -and ($plan.Count -or $runValues.Count)) {
  if (-not $o.yes) {
    $answer = Read-Host $(if ($running.Count) { 'AirVibe is running: stop it and remove these? [y/N]' } else { 'Remove these? [y/N]' })
    if ($answer -notmatch '^[yY]') { $o.dryrun = $true; Write-Host 'Nothing removed.' }
  }
}
if (-not $o.dryrun) {
  foreach ($q in $running) {
    try { Stop-Process -Id $q.Id -Force -ErrorAction Stop; [void]$stopped.Add("$($q.Name) (pid $($q.Id))") }
    catch { if (-not $q.HasExited) { [void]$failed.Add("could not stop $($q.Name) (pid $($q.Id)): quit AirVibe from the tray, then run this again") } }
  }
  foreach ($q in $running) { try { [void]$q.WaitForExit(10000) } catch { } }
  foreach ($p in $plan) {
    try {
      if ($p -eq $Data) {  # AirVibe's own entries, then the folder only when nothing else is left in it
        foreach ($e in @(DataEntries | Where-Object { Removable $_.Name })) { Remove-Item -LiteralPath $e.FullName -Recurse -Force -ErrorAction Stop }
        if ((DataEntries).Count) { [void]$removed.Add("AirVibe's files in $p"); continue }
      }
      Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction Stop; [void]$removed.Add($p)
    }
    catch { [void]$failed.Add("$p ($($_.Exception.Message))") }
  }
  foreach ($v in $runValues) {
    try { Remove-ItemProperty -Path $runKey -Name $v -ErrorAction Stop; [void]$removed.Add("start-with-Windows entry $v") }
    catch { [void]$failed.Add("start-with-Windows entry $v") }
  }
}
$r = [ordered]@{ ok = ($failed.Count -eq 0); dry_run = [bool]$o.dryrun; removed = @($removed); stopped = @($stopped); would_stop = @($(if ($o.dryrun) { @($running | ForEach-Object { "$($_.Name) (pid $($_.Id))" }) } else { @() }));
  would_remove = @($(if ($o.dryrun) { @($plan) + @($runValues | ForEach-Object { "start-with-Windows entry $_" }) } else { @() }));
  kept = @($kept); manual = @($manual); failed = @($failed) }
$json = $r | ConvertTo-Json -Compress -Depth 4
# ASCII only (\uXXXX), as install.ps1's line: a data folder with Chinese or Japanese letters reads back under any code page
$json = [regex]::Replace($json, '[^\x00-\x7F]', { param($m) '\u{0:x4}' -f [int][char]$m.Value })
Write-Output "$Mark $json"
if ($failed.Count) { exit 1 }
exit 0
