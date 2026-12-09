# Runs the full benchmark build without a person: resumes "e2e.py run" after a usage limit or a round limit,
# then scores and packs the result. Start it from a normal terminal (not from an agent session) in the root of
# the factory checkout, after benchmark\preflight-run.ps1 printed READY.
#
#   .\benchmark\run-unattended.ps1 -Remote https://<host>/<org>/<repo>.git -Name v1 [-Tool copilot] [-BudgetUsd 300]
#       [-Like <manifest.json> | -TemplateRef <commit>]
#
# Log: benchmark\runs\unattended-<tool>-<name>.log (every line with a time stamp).
# Final state: benchmark\runs\unattended-<tool>-<name>.result.txt (DONE, STOPPED ... or FAILED ...).
param(
    [Parameter(Mandatory = $true)][string]$Remote,
    [string]$Name = 'v1',
    [string]$Tool = 'copilot',
    [int]$Rep = 1,
    [double]$BudgetUsd = -1,          # -1: keep what the run has; 0 removes the limit
    [double]$BudgetNative = -1,
    [string]$TemplateRef = '',        # first start: factory commit for the template, brief, answers, and prompts
    [string]$Like = '',               # first start: manifest.json of the run to copy exactly (relative to -BenchDir)
    [string]$BenchDir = (Get-Location).Path,
    [string]$Python = 'python',
    [string]$Distro = '',             # empty: the distro of the keep-alive, else the WSL default distro
    [int]$LimitWaitMinutes = 60,      # wait after a usage limit (exit 2) before the next attempt
    [int]$MaxLimitWaits = 72,         # give up after this many usage-limit waits in a row
    [int]$MaxStalls = 2,              # exit 3 (rounds without progress): retries before stopping
    [int]$MaxAttempts = 40,           # all "run" starts together
    [switch]$UnblockFirst,            # before the first start: e2e.py unblock (statistics, open PRs up to date with main, merged)
    [switch]$UnblockOnStall,          # after every exit 3: e2e.py unblock, then the next start
    [ValidateSet('pr', 'main')][string]$UnblockPrefer = 'pr',   # side a conflicting hunk takes
    [switch]$UnblockDrafts,           # unblock also draft pull requests
    [switch]$UnblockDependabot,       # unblock also Dependabot pull requests (each starts CI on the shared runner)
    [switch]$NoScore,
    [switch]$NoKeepAlive              # do not keep the WSL runner VM alive (runner not in WSL)
)
$ErrorActionPreference = 'Continue'
. (Join-Path $PSScriptRoot '..\sdlc\actions-runner\wsl-distro.ps1')
$Distro = (Resolve-RunnerDistro $Distro).Name
Set-Location $BenchDir
$BenchDir = (Get-Location).Path   # absolute: the .NET file calls below do not follow the PowerShell location
$env:PYTHONUNBUFFERED = '1'
$runsDir = Join-Path $BenchDir 'benchmark\runs'
New-Item -ItemType Directory -Force $runsDir | Out-Null
$logFile = Join-Path $runsDir "unattended-$Tool-$Name.log"
$resultFile = Join-Path $runsDir "unattended-$Tool-$Name.result.txt"
# UTF-8 without a byte order mark in every PowerShell: -Encoding utf8 of Windows PowerShell 5.1 writes one
$utf8 = New-Object Text.UTF8Encoding $false
# rounds without progress that end one start with exit 3: limits.stalled_rounds of benchmark\e2e.json
$cfgText = Get-Content -Raw -Encoding UTF8 (Join-Path $BenchDir 'benchmark\e2e.json') -ErrorAction SilentlyContinue
$stalledRounds = if ($cfgText) { ($cfgText | ConvertFrom-Json).limits.stalled_rounds } else { $null }
$stallText = if ($stalledRounds) { "no progress in $stalledRounds rounds" } else { 'rounds without progress' }

function Add-Line([string]$path, [string]$line) { [IO.File]::AppendAllText($path, $line + [Environment]::NewLine, $utf8) }

function Write-Log([string]$msg) {
    $line = "{0}  {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
    Write-Host $line
    Add-Line $logFile $line
}

function Set-Result([string]$text) {
    [IO.File]::WriteAllText($resultFile, ("{0}  {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $text) + [Environment]::NewLine, $utf8)
    Write-Log "RESULT: $text"
}

function Invoke-Bench([string[]]$argList) {
    Write-Log ("> $Python benchmark/e2e.py " + ($argList -join ' '))
    & $Python benchmark/e2e.py @argList 2>&1 | ForEach-Object {
        $line = "$_"
        Write-Host $line
        Add-Line $logFile $line
    }
    $code = $LASTEXITCODE
    Write-Log "exit $code"
    return $code
}

function Start-KeepAlive {
    if ($NoKeepAlive) { return }
    $running = Test-KeepAlive $Distro
    if (-not $running) {
        Start-Process wsl.exe "-d $Distro --exec sleep infinity" -WindowStyle Hidden
        Write-Log "started the WSL keep-alive for $Distro (the runner service stops when the WSL VM idles out)"
    }
}

# keep Windows awake while this script runs (no admin needed; ends with the process)
Add-Type -Namespace Sdlc -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
[void][Sdlc.Power]::SetThreadExecutionState([uint32]'0x80000001')   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED

foreach ($k in 'CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CODEX_THREAD_ID', 'CODEX_SANDBOX', 'FACTORY_SESSION_ID', 'SDLC_RUNNER_TASK', 'COPILOT_AGENT_SESSION_ID') {
    if ([Environment]::GetEnvironmentVariable($k)) { Write-Log "WARNING: $k is set: e2e.py run refuses agent sessions; start this from a plain terminal" }
}

Write-Log "unattended run: tool $Tool, name $Name, rep $Rep, remote $Remote, log $logFile"
$runArgs = @('run', '--tool', $Tool, '--name', $Name, '--rep', "$Rep", '--remote', $Remote)   # --remote is used only when the workspace does not exist yet
if ($BudgetUsd -ge 0) { $runArgs += @('--budget-usd', "$BudgetUsd") }
if ($BudgetNative -ge 0) { $runArgs += @('--budget-native', "$BudgetNative") }
if ($TemplateRef) { $runArgs += @('--template-ref', $TemplateRef) }
if ($Like) { $runArgs += @('--like', $Like) }

function Invoke-Unblock([string]$why) {
    Write-Log "unblock ($why): statistics, open pull requests up to date with main, merge; recorded as an intervention"
    $unblockArgs = @('unblock', '--tool', $Tool, '--name', $Name, '--rep', "$Rep", '--prefer', $UnblockPrefer)
    if ($UnblockDrafts) { $unblockArgs += '--include-drafts' }
    if ($UnblockDependabot) { $unblockArgs += '--include-dependabot' }
    $code = Invoke-Bench $unblockArgs
    if ($code -eq 1) { Write-Log 'unblock exit 1: some pull requests are not merged yet (see above); the run goes on' }
    elseif ($code -ne 0) { Write-Log "unblock exit ${code}: unblock did not run through (see the lines above); the run goes on" }
}

if ($UnblockFirst) { Invoke-Unblock 'before the first start' }
$attempt = 0; $limitWaits = 0; $stalls = 0; $final = $null
while ($attempt -lt $MaxAttempts) {
    $attempt++
    Start-KeepAlive
    Write-Log "attempt $attempt of $MaxAttempts"
    $code = Invoke-Bench $runArgs
    if ($code -ne 2) { $limitWaits = 0 }
    switch ($code) {
        0 { $final = 'done'; break }
        2 {
            $limitWaits++
            if ($limitWaits -gt $MaxLimitWaits) { $final = "STOPPED: usage limit still reached after $MaxLimitWaits waits"; break }
            Write-Log "usage limit: waiting $LimitWaitMinutes min ($limitWaits/$MaxLimitWaits)"
            Start-Sleep -Seconds ($LimitWaitMinutes * 60)
            continue
        }
        3 {
            $stalls++
            if ($stalls -gt $MaxStalls) { $final = "STOPPED (exit 3): $stalls times rounds without progress; read the last sessions\NNN.stdout.txt in benchmark\runs\$Name\$Tool\rep-$Rep"; break }
            Write-Log "${stallText}: retry $stalls/$MaxStalls"
            if ($UnblockOnStall) { Invoke-Unblock 'after exit 3' }
            continue
        }
        4 { Write-Log 'round limit of this start reached: next start'; continue }
        5 { $final = 'STOPPED (exit 5): budget used up; start again with a higher -BudgetUsd / -BudgetNative'; break }
        6 { $final = "STOPPED (exit 6): GitHub configuration of the application repository failed; read github-setup.txt in benchmark\runs\$Name\$Tool\rep-$Rep"; break }
        default { $final = "STOPPED (exit $code): read the end of $logFile"; break }
    }
    if ($final) { break }
}
if (-not $final) { $final = "STOPPED: $MaxAttempts starts without finishing" }

if ($final -ne 'done') {
    Set-Result $final
    [void][Sdlc.Power]::SetThreadExecutionState([uint32]'0x80000000')
    exit 1
}

$scoreCode = 0
if (-not $NoScore) { $scoreCode = Invoke-Bench @('score', '--tool', $Tool, '--name', $Name, '--rep', "$Rep") }
$packCode = Invoke-Bench @('pack', '--tool', $Tool, '--name', $Name, '--rep', "$Rep")
if ($scoreCode -eq 0 -and $packCode -eq 0) {
    Set-Result "DONE: built (G3 approved), scored and packed; the bundle path is in $logFile"
    $rc = 0
} else {
    Set-Result "DONE with errors: build finished, score exit $scoreCode, pack exit $packCode; rerun them by hand"
    $rc = 1
}
[void][Sdlc.Power]::SetThreadExecutionState([uint32]'0x80000000')
exit $rc
