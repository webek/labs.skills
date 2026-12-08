<#
.SYNOPSIS
  Read-only check, before a full unattended benchmark run, that everything the run needs from start to finish works.

.DESCRIPTION
  Changes nothing on GitHub or on this machine, except one test run of the runner-check workflow in -TestRepo (a
  separate repository, never the application repository, which must stay empty). Prints OK / WARN / FAIL per line and
  ends with READY or NOT READY. Run it from the root of the factory checkout (the folder with benchmark/e2e.py).
  The runner rows come from sdlc/actions-runner/check-runner.ps1. The host is -GhHost, else GH_HOST, else github.com.

.EXAMPLE
  .\benchmark\preflight-run.ps1 -Org my-org -Repo teamboard-copilot -TestRepo runner-check

.EXAMPLE
  .\benchmark\preflight-run.ps1 -Org my-org -Repo teamboard-factory -Tool factory -Like benchmark\runs\v2-copilot-manifest.json
#>
param(
    [Parameter(Mandatory = $true)][string]$Org,
    [Parameter(Mandatory = $true)][string]$Repo,
    [string]$TestRepo = 'runner-check',
    [string]$GhHost = $(if ($env:GH_HOST) { $env:GH_HOST } else { 'github.com' }),
    [string]$Tool = 'copilot',
    [string]$Distro = '',             # empty: the distro of the keep-alive, else the WSL default distro
    [string]$RunnerName = "$($env:COMPUTERNAME.ToLower())-wsl",
    [string]$BenchDir = (Get-Location).Path,
    [string]$TemplateRef = '',        # the run takes the factory template from this commit
    [string]$Like = '',               # or from the factory_commit of this manifest.json (relative to -BenchDir)
    [switch]$SkipRunnerTest
)
$ErrorActionPreference = 'Continue'
. (Join-Path $PSScriptRoot '..\sdlc\actions-runner\wsl-distro.ps1')
$Distro = (Resolve-RunnerDistro $Distro).Name
$env:GH_HOST = $GhHost
$env:SDLC_RUNNER_NAME = $RunnerName
$script:fails = 0; $script:warns = 0
function Row([string]$Status, [string]$Name, [string]$Detail) {
    $color = @{ OK = 'Green'; WARN = 'Yellow'; FAIL = 'Red' }[$Status]
    if ($Status -eq 'FAIL') { $script:fails++ } elseif ($Status -eq 'WARN') { $script:warns++ }
    Write-Host ("{0,-4}  {1,-34}  {2}" -f $Status, $Name, $Detail) -ForegroundColor $color
}
$full = "$Org/$Repo"
Push-Location $BenchDir
try {
    if (-not (Test-Path 'benchmark/e2e.py')) { Row FAIL 'benchmark checkout' "no benchmark/e2e.py in $BenchDir (use -BenchDir)"; exit 1 }

    # ------------------------------------------------------------------------------------------------ this machine
    Write-Host "`n-- machine" -ForegroundColor Cyan
    $checkOut = & python benchmark/e2e.py check --tool $Tool 2>&1 | Out-String
    $last = ($checkOut.Trim() -split "`n")[-1]
    if ($last -match '^READY') { Row OK 'e2e.py check' $last.Trim() } else {
        Row FAIL 'e2e.py check' $last.Trim()
        $checkOut -split "`n" | Where-Object { $_ -match '^FAIL' } | ForEach-Object { Write-Host "        $_" }
    }

    & git fetch -q origin 2>$null
    $behind = (& git rev-list --count 'HEAD..origin/main' 2>$null | Out-String).Trim()
    if ($behind -eq '0') { Row OK 'factory checkout up to date' 'HEAD contains origin/main' }
    elseif ($behind) { Row FAIL 'factory checkout up to date' "$behind commit(s) behind origin/main: git pull, then probe again" }
    else { Row WARN 'factory checkout up to date' 'cannot compare with origin/main' }

    $named = 'HEAD'; $want = ''
    if ($Like) { try { $named = (Get-Content -Raw $Like -ErrorAction Stop | ConvertFrom-Json).factory_commit } catch { $named = '' } }
    elseif ($TemplateRef) { $named = $TemplateRef }
    if ($named) { $want = (& git rev-parse --verify --quiet "$named^{commit}" 2>$null | Out-String).Trim() }
    if ($Like -and $TemplateRef) { Row FAIL 'template commit' 'give -Like or -TemplateRef, not both' }
    elseif (-not $want) { Row FAIL 'template commit' "$named is not in this checkout (or -Like is not a run's manifest.json): git fetch origin" }
    else { Row OK 'template commit' "$($want.Substring(0, 7)) (the run and the probe take the factory template from it)" }

    $probeCmd = "python benchmark/e2e.py probe --tool $Tool" + $(if ($Like) { " --like $Like" } elseif ($TemplateRef) { " --template-ref $TemplateRef" } else { '' })
    $summary = 'benchmark/runs/probe/' + $Tool + '/summary.json'
    if (Test-Path $summary) {
        $s = Get-Content -Raw $summary | ConvertFrom-Json
        $bad = @('skills_seen', 'agents_seen', 'hooks_ran', 'allowed_ran', 'guard_blocked') | Where-Object { $s.factory.$_ -ne 'ok' }
        $probeTime = [datetime]$s.started
        $headTime = [datetime](((& git log -1 --format=%cI HEAD) | Out-String).Trim())
        $probed = if ($s.template_commit) { "$($s.template_commit)" } else { '' }
        $otherTemplate = $want -and $(if ($probed) { $probed -ne $want } else { [bool]($Like -or $TemplateRef) })
        $probedShort = if ($probed) { $probed.Substring(0, [Math]::Min(7, $probed.Length)) } else { 'unrecorded' }
        if ($bad) { Row FAIL 'probe' "not ok: $($bad -join ', '); run $probeCmd" }
        elseif ($otherTemplate) { Row FAIL 'probe' "ran on template $probedShort, the run will use $($want.Substring(0, 7)): run $probeCmd" }
        elseif ($probeTime -lt $headTime) { Row FAIL 'probe' "older than the current HEAD commit: run $probeCmd" }
        else { Row OK 'probe' "all five checks ok on template $(if ($want) { $want.Substring(0, 7) } else { 'unknown' }) ($($s.started))" }
    } else { Row FAIL 'probe' "no ${summary}: run $probeCmd" }

    & docker info *> $null
    if ($LASTEXITCODE -eq 0) { Row OK 'Docker engine (Windows)' 'running (score starts the app with run dev)' }
    else { Row FAIL 'Docker engine (Windows)' 'not running: start Docker Desktop and set it to start at sign-in' }

    foreach ($pair in @(@('STANDBYIDLE', 'sleep'), @('HIBERNATEIDLE', 'hibernate'))) {
        $q = (& powercfg /query SCHEME_CURRENT SUB_SLEEP $pair[0] 2>$null | Out-String)
        $ac = [regex]::Match($q, '(?m)^\s*Current AC Power Setting Index:\s*0x([0-9a-f]+)')
        if (-not $ac.Success) { Row WARN "power: $($pair[1]) on AC" 'cannot read (powercfg)' }
        elseif ([Convert]::ToInt64($ac.Groups[1].Value, 16) -eq 0) { Row OK "power: $($pair[1]) on AC" 'never' }
        else { Row FAIL "power: $($pair[1]) on AC" "after $([Convert]::ToInt64($ac.Groups[1].Value, 16) / 60) min: powercfg /change $(if ($pair[1] -eq 'sleep') {'standby'} else {'hibernate'})-timeout-ac 0" }
    }
    $wu = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings' -ErrorAction SilentlyContinue
    if ($wu -and $wu.PauseUpdatesExpiryTime) { Row OK 'Windows Update' "paused until $($wu.PauseUpdatesExpiryTime)" }
    else { Row WARN 'Windows Update' 'not paused: an update restart stops the run (Settings > Windows Update > Pause updates)' }

    # ------------------------------------------------------------------------------------------------ GitHub
    Write-Host "`n-- GitHub $GhHost" -ForegroundColor Cyan
    & gh auth status --hostname $GhHost *> $null
    if ($LASTEXITCODE -eq 0) { Row OK 'gh signed in' $GhHost } else { Row FAIL 'gh signed in' "gh auth login --hostname $GhHost" }

    $admin = (& gh api "repos/$full" --jq '.permissions.admin' 2>$null | Out-String).Trim()
    if ($admin -eq 'true') { Row OK 'app repository' "$full, you are admin" }
    elseif ($LASTEXITCODE -ne 0) { Row FAIL 'app repository' "$full not readable (create it empty, without README)" }
    else { Row FAIL 'app repository' "${full}: you are not admin" }
    & gh api "repos/$full/rulesets" *> $null
    if ($LASTEXITCODE -eq 0) { Row OK 'rulesets available' $full } else { Row FAIL 'rulesets available' "$full has no rulesets API (plan or visibility)" }
    $branches = (& gh api "repos/$full/branches" --jq 'length' 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { Row FAIL 'app repository empty' 'cannot list branches' }
    elseif ($branches -eq '0' -or $branches -eq '') { Row OK 'app repository empty' 'no branches' }
    else { Row FAIL 'app repository empty' "$branches branch(es): every run needs a new empty repository" }
    $perm = & gh api "repos/$full/actions/permissions" 2>$null
    $perm = if ($LASTEXITCODE -eq 0 -and $perm) { $perm | ConvertFrom-Json } else { $null }
    if ($perm -and $perm.enabled) {
        if ($perm.allowed_actions -eq 'all') { Row OK 'Actions enabled' 'all actions allowed' }
        else { Row WARN 'Actions enabled' "allowed_actions=$($perm.allowed_actions): actions/checkout, setup-python and setup-node must be allowed" }
    } elseif ($perm) { Row FAIL 'Actions enabled' "Actions are off for $full" }
    else { Row FAIL 'Actions enabled' "cannot read the Actions settings of $full" }

    # ------------------------------------------------------------------------------------------------ runner
    # the generic check prints its own rows and ends with RUNNER READY or RUNNER NOT READY; its exit code is one row here
    $check = 'sdlc/actions-runner/check-runner.ps1'
    if (-not (Test-Path $check)) { Row FAIL 'self-hosted runner' "no $check in $BenchDir" }
    else {
        & (Resolve-Path $check).Path -Org $Org -Repo $Repo -TestRepo $TestRepo -GhHost $GhHost -Distro $Distro -RunnerName $RunnerName -SkipRunnerTest:$SkipRunnerTest
        if ($LASTEXITCODE -eq 0) { Row OK 'self-hosted runner' 'check-runner.ps1: RUNNER READY' }
        else { Row FAIL 'self-hosted runner' 'check-runner.ps1: RUNNER NOT READY (its FAIL rows are above)' }
    }
} finally { Pop-Location }

Write-Host ''
if ($script:fails) { Write-Host "NOT READY: $($script:fails) failed, $($script:warns) warnings" -ForegroundColor Red; exit 1 }
Write-Host "READY: 0 failed, $($script:warns) warnings. Start: .\benchmark\run-unattended.ps1 -Remote https://$GhHost/$full.git -Name v1 -Tool $Tool -Distro $Distro" -ForegroundColor Green
exit 0
