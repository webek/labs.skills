<#
.SYNOPSIS
  Read-only check that the self-hosted runner on this machine serves a repository: registered for the repository or
  its organization, online, labelled ubuntu-latest, WSL kept alive, service running, docker reachable, test job green.

.DESCRIPTION
  Changes nothing on GitHub or on this machine, except one run of the runner-check workflow in -TestRepo (a separate
  repository, never the project repository); -SkipRunnerTest leaves that run out. Prints OK / WARN / FAIL per line
  and ends with RUNNER READY (exit 0) or RUNNER NOT READY (exit 1). The host is -GhHost, else the environment
  variable GH_HOST, else github.com. Standard: sdlc/standards/self-hosted-runner.md.

.EXAMPLE
  .\check-runner.ps1 -Org my-org -Repo my-app
.EXAMPLE
  .\check-runner.ps1 -Org my-org -Repo my-app -SkipRunnerTest
#>
param(
    [Parameter(Mandatory = $true)][string]$Org,
    [Parameter(Mandatory = $true)][string]$Repo,
    [string]$TestRepo = 'runner-check',
    [string]$GhHost = $(if ($env:GH_HOST) { $env:GH_HOST } else { 'github.com' }),
    [string]$Distro = '',             # empty: the distro of the keep-alive, else the WSL default distro (wsl-distro.ps1)
    [string]$RunnerName = "$($env:COMPUTERNAME.ToLower())-wsl",
    [switch]$SkipRunnerTest
)
$ErrorActionPreference = 'Continue'
. (Join-Path $PSScriptRoot 'wsl-distro.ps1')
$d = Resolve-RunnerDistro $Distro
$Distro = $d.Name
$env:GH_HOST = $GhHost
$env:SDLC_RUNNER_NAME = $RunnerName
$script:fails = 0; $script:warns = 0
function Row([string]$Status, [string]$Name, [string]$Detail) {
    $color = @{ OK = 'Green'; WARN = 'Yellow'; FAIL = 'Red' }[$Status]
    if ($Status -eq 'FAIL') { $script:fails++ } elseif ($Status -eq 'WARN') { $script:warns++ }
    Write-Host ("{0,-4}  {1,-34}  {2}" -f $Status, $Name, $Detail) -ForegroundColor $color
}
$full = "$Org/$Repo"

Write-Host "`n-- self-hosted runner '$RunnerName' for $full on $GhHost" -ForegroundColor Cyan
& gh auth status --hostname $GhHost *> $null
$ghOk = $LASTEXITCODE -eq 0
# a runner of the app repository itself (no organization admin needed) or of the organization
$r = $null; $scope = ''
if ($ghOk) {
    foreach ($sc in @("repos/$full", "orgs/$Org")) {
        $x = & gh api --paginate "$sc/actions/runners?per_page=100" --jq '.runners[] | select(.name == $ENV.SDLC_RUNNER_NAME)' 2>$null
        if ($LASTEXITCODE -eq 0 -and $x) { $r = $x | ConvertFrom-Json; $scope = $sc; break }
    }
}
if (-not $ghOk) { Row FAIL 'runner registered' "gh is not signed in on ${GhHost}: gh auth login --hostname $GhHost" }
elseif (-not $r) { Row FAIL 'runner registered' "no runner '$RunnerName' for $full or ${Org}: setup-runner.ps1 -Org $Org -Repo $Repo" }
else {
    Row OK 'runner registered' $(if ($scope -like 'repos/*') { "for the repository $full" } else { "for the organization $Org" })
    $labels = @($r.labels | ForEach-Object { $_.name })
    if ($r.status -eq 'online') { Row OK 'runner online' "busy=$($r.busy)" } else { Row FAIL 'runner online' "status=$($r.status)" }
    if ($labels -contains 'ubuntu-latest') { Row OK 'runner label' ($labels -join ',') } else { Row FAIL 'runner label' "no ubuntu-latest in $($labels -join ',')" }
    $groupId = $r.runner_group_id
    $g = $null
    if ($scope -like 'orgs/*') {
    $g = & gh api "orgs/$Org/actions/runner-groups/$groupId" 2>$null
    $g = if ($LASTEXITCODE -eq 0 -and $g) { $g | ConvertFrom-Json } else { $null }
    if (-not $g) { Row WARN 'runner group reaches the repo' 'cannot read the group (organization admin needed)' }
    elseif ($g.visibility -eq 'all') { Row OK 'runner group reaches the repo' "$($g.name): all repositories" }
    else {
        $ids = & gh api --paginate "orgs/$Org/actions/runner-groups/$groupId/repositories?per_page=100" --jq '.repositories[].full_name' 2>$null
        if ($LASTEXITCODE -ne 0) { Row WARN 'runner group reaches the repo' "cannot read the repositories of $($g.name) (organization admin needed)" }
        elseif ($ids -contains $full) { Row OK 'runner group reaches the repo' "$($g.name): $full selected" }
        else { Row FAIL 'runner group reaches the repo' "$($g.name) is '$($g.visibility)' without ${full}: setup-runner.ps1 -Org $Org -FixGroup" }
    }
    }
    if ($g -and $g.visibility -ne 'private' -and -not $g.allows_public_repositories) {
        $vis = (& gh api "repos/$full" --jq '.visibility' 2>$null | Out-String).Trim()
        if ($vis -eq 'public') { Row FAIL 'runner group and public repo' "$full is public and the group refuses public repositories: a self-hosted runner must not serve a public repository (standard, Security)" }
    }
}
$installed = @((& wsl.exe -l -q 2>$null) | ForEach-Object { ("$_" -replace "`0", '').Trim() } | Where-Object { $_ })
if ($installed -contains $Distro) { Row OK 'WSL distro' "$Distro ($($d.Source))" }
else { Row FAIL 'WSL distro' "$Distro not installed: pass -Distro <name> (installed: $($installed -join ', '))" }
$keep = Test-KeepAlive $Distro
if ($keep) { Row OK 'WSL keep-alive' "PID $($keep[0].ProcessId)" } else { Row FAIL 'WSL keep-alive' "setup-runner.ps1 -Org $Org -Distro $Distro -KeepAliveOnly" }
# unit names: actions.runner.<org>.<name> or actions.runner.<org>-<repo>.<name> (svc.sh)
$units = @(& wsl.exe -d $Distro -u root --exec systemctl list-units --type=service --all --no-legend --plain 'actions.runner.*' 2>$null |
    ForEach-Object { ("$_" -replace "`0", '').Trim() } | Where-Object { $_ })
$mine = @($units | Where-Object { $_ -like "actions.runner.$Org-$Repo.*" -or $_ -like "actions.runner.$Org.*" })
if (-not $mine) { $mine = @($units | Where-Object { $_ -like "actions.runner.$Org-$($Repo.Substring(0, [Math]::Min(8, $Repo.Length)))*" }) }  # svc.sh shortens long names
if (-not $mine) { Row FAIL 'runner service in WSL' "no service for $full or ${Org}: setup-runner.ps1 -Org $Org -Repo $Repo -Distro $Distro" }
elseif ($mine[0] -match '\sactive\s+running') { Row OK 'runner service in WSL' ($mine[0] -split '\s+')[0] }
else { Row FAIL 'runner service in WSL' "$($mine[0]): setup-runner.ps1 -Org $Org -Repo $Repo -Distro $Distro" }
function Get-WslVersion([string]$Command) {
    # the version a command prints inside the distro; empty when wsl.exe or the command fails (no error text as version)
    $out = (& wsl.exe -d $Distro --exec bash -c "$Command 2>/dev/null" 2>$null | Out-String).Replace("`0", '').Trim()
    if ($LASTEXITCODE -eq 0 -and $out -match '^\d+(\.\d+)+') { return $out }
    return ''
}
$pwshWsl = Get-WslVersion "pwsh -NoLogo -NoProfile -Command '`$PSVersionTable.PSVersion.ToString()'"
if ($pwshWsl) { Row OK 'pwsh inside WSL' $pwshWsl } else { Row FAIL 'pwsh inside WSL' "missing: app CI runs pwsh ./run.ps1 (exit 127); setup-runner.ps1 -Org $Org -Repo $Repo -Distro $Distro installs it" }
$dockerWsl = Get-WslVersion "docker version --format '{{.Server.Version}}'"
if ($dockerWsl) { Row OK 'docker inside WSL' $dockerWsl } else { Row WARN 'docker inside WSL' 'not reachable: app CI with containers or services would fail (Docker Desktop > Settings > Resources > WSL integration)' }

if (-not $SkipRunnerTest -and $ghOk) {
    $t0 = (Get-Date).ToUniversalTime().AddSeconds(-30)
    & gh workflow run runner-check.yml -R "$Org/$TestRepo" *> $null
    if ($LASTEXITCODE -ne 0) { Row FAIL 'test job on the runner' "cannot start runner-check in $Org/${TestRepo}: setup-runner.ps1 -Org $Org -TestRepo $TestRepo" }
    else {
        $run = $null
        foreach ($i in 1..60) {
            Start-Sleep -Seconds 10
            # only the run this check started: an older completed run must not count
            $runs = & gh run list -R "$Org/$TestRepo" --workflow runner-check.yml --event workflow_dispatch --limit 5 --json databaseId,status,conclusion,createdAt 2>$null | ConvertFrom-Json
            $run = @($runs | Where-Object { ([datetime]$_.createdAt).ToUniversalTime() -ge $t0 } | Select-Object -First 1)
            if ($run -and $run[0].status -eq 'completed') { break }
        }
        if (-not $run -or $run[0].status -ne 'completed') { Row FAIL 'test job on the runner' 'did not finish in 10 minutes' }
        else {
            $jobsApi = "repos/$Org/$TestRepo/actions/runs/$($run[0].databaseId)/jobs"
            $on = (& gh api $jobsApi --jq '.jobs[0].runner_name' | Out-String).Trim()
            $jobsRead = $LASTEXITCODE -eq 0
            if ($run[0].conclusion -ne 'success') { Row FAIL 'test job on the runner' "$($run[0].conclusion): gh run view $($run[0].databaseId) -R $Org/$TestRepo --log" }
            elseif (-not $jobsRead) { Row FAIL 'test job on the runner' "cannot read where the job ran: gh api $jobsApi" }
            elseif ($on -ne $RunnerName) { Row FAIL 'test job on the runner' "ran on '$on' (GitHub-hosted): an organization admin must disable them, or the workflows need runs-on: self-hosted" }
            else { Row OK 'test job on the runner' "success on $on (setup-python 3.12, setup-node 22, gitleaks, docker)" }
        }
    }
}

Write-Host ''
if ($script:fails) { Write-Host "RUNNER NOT READY: $($script:fails) failed, $($script:warns) warnings" -ForegroundColor Red; exit 1 }
Write-Host "RUNNER READY: 0 failed, $($script:warns) warnings" -ForegroundColor Green
exit 0
