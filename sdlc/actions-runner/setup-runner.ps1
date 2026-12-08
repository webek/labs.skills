<#
.SYNOPSIS
  Sets up a GitHub Actions self-hosted runner for a factory project inside WSL2 (Ubuntu) on this Windows machine,
  registers it for one repository (-Repo) or for the whole organization with the label ubuntu-latest, keeps WSL
  alive, and checks it with a test workflow. A person runs it, never an agent.

.DESCRIPTION
  The factory's workflows use `runs-on: ubuntu-latest`. A Linux runner with that label takes those jobs, so CI runs
  without GitHub-hosted runners or minutes. Needs: WSL2 with the distro installed and a normal user in it, gh signed
  in on the host as admin of the repository (-Repo) or of the organization, Docker Desktop with WSL integration for
  the distro (for app CI with containers). The host is -GhHost, else the environment variable GH_HOST, else github.com.
  Run it again at any time: every step skips what is already done. After a reboot run it with -KeepAliveOnly.
  Standard: sdlc/standards/self-hosted-runner.md.

.EXAMPLE
  One runner per repository (repository admin is enough), each in its own folder and service on this machine.
  .\setup-runner.ps1 -Org my-org -Repo runner-check -TestRepo runner-check   # test runner, proves the set-up
  .\setup-runner.ps1 -Org my-org -Repo my-app                                # the project repository
.EXAMPLE
  Organization admin: one runner for every repository of the organization.
  .\setup-runner.ps1 -Org my-org -TestRepo runner-check
.EXAMPLE
  .\setup-runner.ps1 -Org my-org -KeepAliveOnly
#>
param(
    [Parameter(Mandatory = $true)][string]$Org,
    [string]$GhHost = $(if ($env:GH_HOST) { $env:GH_HOST } else { 'github.com' }),
    [string]$Distro = '',             # empty: the distro of the keep-alive, else the WSL default distro (wsl-distro.ps1)
    [string]$Labels = 'ubuntu-latest',
    [string]$RunnerName = "$($env:COMPUTERNAME.ToLower())-wsl",
    [string]$TestRepo = '',
    [string]$Repo = '',               # register for this repository only (no organization admin needed)
    [switch]$FixGroup,
    [switch]$KeepAliveOnly
)
# Continue: under Windows PowerShell 5.1, Stop turns every stderr line of wsl.exe or gh into a terminating error;
# every step checks exit codes instead.
$ErrorActionPreference = 'Continue'
$env:GH_HOST = $GhHost
$env:SDLC_RUNNER_NAME = $RunnerName  # read by jq as $ENV.SDLC_RUNNER_NAME (no quotes in arguments: 5.1 drops them)
. (Join-Path $PSScriptRoot 'wsl-distro.ps1')
$distroInfo = Resolve-RunnerDistro $Distro
$Distro = $distroInfo.Name

function Step([string]$Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }
function Fail([string]$Text) { Write-Host "FAIL: $Text" -ForegroundColor Red; exit 1 }
function Ok([string]$Text) { Write-Host "OK:   $Text" -ForegroundColor Green }

function Start-KeepAlive {
    # WSL stops an idle distro, and the runner service with it; a hidden `sleep infinity` keeps it running until logoff.
    $running = Test-KeepAlive $Distro
    if ($running) { Ok "WSL keep-alive already running (PID $($running[0].ProcessId))"; return }
    $p = Start-Process wsl.exe -ArgumentList "-d $Distro --exec sleep infinity" -WindowStyle Hidden -PassThru
    Ok "WSL keep-alive started (PID $($p.Id)); it ends at logoff or reboot: then run this script with -Distro $Distro -KeepAliveOnly"
}

function Get-Group([string]$Id) {
    # one runner group of the organization as an object; $null when it cannot be read
    $json = & gh api "orgs/$Org/actions/runner-groups/$Id" 2>$null
    if ($LASTEXITCODE -eq 0 -and $json) { return ($json | ConvertFrom-Json) }
    return $null
}

function Get-GroupChange($Before, $After) {
    # names of the settings of a runner group that differ, apart from the repository access itself
    $skip = 'visibility', 'selected_repositories_url'  # the URL exists only while the access is 'selected'
    $names = @($Before.PSObject.Properties.Name) + @($After.PSObject.Properties.Name) | Select-Object -Unique
    return @($names | Where-Object { $skip -notcontains $_ -and (ConvertTo-Json $Before.$_ -Compress) -cne (ConvertTo-Json $After.$_ -Compress) })
}

function Invoke-Wsl([string[]]$WslArgs, [string]$User = '', [string]$InputText = '') {
    $a = @('-d', $Distro)
    if ($User) { $a += @('-u', $User) }
    $a += @('--exec') + $WslArgs  # --exec: no Linux shell in between, so Windows paths keep their backslashes
    # stdin is always a pipe (one empty line unless -InputText is given): nothing inside WSL can wait for the console
    $out = $InputText | & wsl.exe @a 2>&1
    $out | ForEach-Object { Write-Host "   $_" }
    return $LASTEXITCODE
}

# ---------------------------------------------------------------------------------------------------- prerequisites
Step "WSL distro '$Distro'"
if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { Fail 'wsl.exe not found: install WSL2 (wsl --install) and reboot' }
$distros = (& wsl.exe -l -q) -replace "`0", '' | Where-Object { $_.Trim() }
if ($distros -notcontains $Distro) { Fail "distro '$Distro' not installed: wsl --install -d $Distro, create its user, then run this script again" }
Ok "found $Distro ($($distroInfo.Source))"

if ($KeepAliveOnly) {
    Step 'keep-alive'
    Start-KeepAlive
    Invoke-Wsl @('systemctl', 'is-active', 'actions.runner.*') | Out-Null
    exit 0
}

Step "gh on $GhHost"
& gh auth status --hostname $GhHost *> $null
if ($LASTEXITCODE -ne 0) { Fail "gh is not signed in on ${GhHost}: gh auth login --hostname $GhHost" }
Ok 'gh signed in'

# The helper script runs inside WSL; a copy with LF line ends avoids CRLF trouble from editors or git.
$helperWin = Join-Path $env:TEMP 'setup-runner-wsl.sh'
$content = (Get-Content -Raw (Join-Path $PSScriptRoot 'setup-runner-wsl.sh')) -replace "`r`n", "`n"
[IO.File]::WriteAllText($helperWin, $content, [Text.UTF8Encoding]::new($false))
$helper = ((& wsl.exe -d $Distro --exec wslpath -a $helperWin) | Out-String).Trim()
$user = ((& wsl.exe -d $Distro --exec whoami) | Out-String).Trim()
$wslHome = ((& wsl.exe -d $Distro --exec bash -c 'echo $HOME') | Out-String).Trim()
if ($user -eq 'root') { Fail "the default user of $Distro is root; create a normal user (the runner refuses to run as root)" }
$runnerDir = if ($Repo) { "$wslHome/actions-runner-$Org-$Repo" } else { "$wslHome/actions-runner-$Org" }
$scope = if ($Repo) { "repos/$Org/$Repo" } else { "orgs/$Org" }
$runnersApi = "$scope/actions/runners?per_page=100"  # always with --paginate: a page holds at most 100 runners
$scopeUrl = if ($Repo) { "https://$GhHost/$Org/$Repo" } else { "https://$GhHost/$Org" }
$scopeName = if ($Repo) { "$Org/$Repo" } else { $Org }
if ($Repo -and $TestRepo -and $TestRepo -ne $Repo) {
    Fail "-TestRepo must equal -Repo for a repository runner (a test job only reaches runners of its own repository); never test in the app repository"
}

# ---------------------------------------------------------------------------------------------------- runner group
if ($Repo) {
    Step "repository $Org/$Repo"
    $admin = (& gh api "repos/$Org/$Repo" --jq '.permissions.admin' 2>$null | Out-String).Trim()
    if ($admin -ne 'true') { Fail "$Org/$Repo does not exist or you are not its admin (create it first, empty)" }
    Ok 'you are admin of the repository'
} else {
Step "runner groups of $Org"
# every page; --jq prints one group per line as JSON for ConvertFrom-Json. No jq filter with double quotes: Windows PowerShell 5.1 drops them from arguments
$resp = & gh api --paginate "orgs/$Org/actions/runner-groups?per_page=100" --jq '.runner_groups[]' 2>$null
if ($LASTEXITCODE -ne 0 -or -not $resp) { Fail "cannot read the runner groups of ${Org}: organization admin and the gh scope admin:org needed (gh auth refresh --hostname $GhHost --scopes admin:org), or use -Repo <repository>" }
$default = @($resp | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { $_.name -eq 'Default' })[0]
if (-not $default) { Fail "no Default runner group in $Org" }
$groupsUrl = "https://$GhHost/organizations/$Org/settings/actions/runner-groups"
Write-Host "   Default group: visibility=$($default.visibility), public repositories=$($default.allows_public_repositories)"
if ($default.visibility -eq 'all') { Ok 'Default group serves all repositories' }
elseif ($FixGroup) {
    # repository access only: -FixGroup never opens the group to public repositories (the API wants the name in every update)
    $before = Get-Group $default.id
    & gh api -X PATCH "orgs/$Org/actions/runner-groups/$($default.id)" -f name=Default -f visibility=all | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail "could not change the Default group: set its repository access to all repositories at $groupsUrl" }
    Ok 'Default group now serves all repositories'
    # read the group back: the update must change the repository access and nothing else
    $after = Get-Group $default.id
    $changed = if ($before -and $after) { Get-GroupChange $before $after } else { 'not known: the group could not be read before and after the update' }
    if ($changed) { Write-Host "   WARN: other settings of the Default group that changed: $($changed -join ', '); check the group at $groupsUrl" -ForegroundColor Yellow }
    else { Ok 'no other setting of the Default group changed' }
} else {
    Write-Host '   WARN: the new app repository may not see this runner; run again with -FixGroup, or set it in' -ForegroundColor Yellow
    Write-Host "         $groupsUrl" -ForegroundColor Yellow
}
if ($default.allows_public_repositories) { Write-Host "   WARN: the Default group allows public repositories, so their workflows (pull requests from forks included) could run on this machine; switch it off at $groupsUrl" -ForegroundColor Yellow }
}

# ---------------------------------------------------------------------------------------------------- install
Step 'packages and systemd in WSL'
$rc = Invoke-Wsl @('bash', $helper, 'root-prep', $user) -User root
if ($rc -eq 10) {
    Write-Host '   restarting the distro so systemd starts' -ForegroundColor Yellow
    & wsl.exe --terminate $Distro | Out-Null
    Start-Sleep -Seconds 3
    $rc = Invoke-Wsl @('bash', $helper, 'root-prep', $user) -User root
}
if ($rc -ne 0) { Fail "preparing $Distro failed (exit $rc)" }
# the folder name joins owner and repository with one hyphen, as the runner's service name does, so a/b and the organization a-b share it
$was = ((& wsl.exe -d $Distro --exec jq -r .gitHubUrl "$runnerDir/.runner" 2>$null) | Out-String).Trim()
if ($was -like 'http*' -and $was -ne $scopeUrl) { Fail "$runnerDir holds the runner of ${was}, not of ${scopeUrl}: both names give the same folder and service name; register one of them in another WSL distro (-Distro) or on another machine" }

Step 'runner download'
if ((Invoke-Wsl @('env', "RUNNER_DIR=$runnerDir", 'bash', $helper, 'download')) -ne 0) { Fail 'runner download failed' }
if ((Invoke-Wsl @('bash', $helper, 'root-deps', $runnerDir) -User root) -ne 0) { Fail 'runner dependencies failed' }

Step "registration as '$RunnerName' with labels '$Labels'"
# A runner that GitHub no longer lists (removed there, or by GitHub after 14 days offline) keeps its local registration, and the helper would skip it; only a successful, empty answer counts as not listed
$listed = & gh api --paginate $runnersApi --jq '.runners[] | select(.name == $ENV.SDLC_RUNNER_NAME) | .id' 2>$null
if ($LASTEXITCODE -eq 0 -and -not $listed -and (Invoke-Wsl @('bash', $helper, 'root-forget', $runnerDir, $scopeUrl, $RunnerName) -User root) -ne 0) { Fail "the old registration in $runnerDir was not removed (see above)" }
$token = & gh api -X POST "$scope/actions/runners/registration-token" --jq .token 2>$null
if ($LASTEXITCODE -ne 0 -or -not $token) {
    if ($Repo) { Fail "no registration token for ${scopeName}: an organization or enterprise policy may forbid repository-level runners (ask an organization admin to allow them for this repository, or to register an organization runner)" }
    Fail "no registration token for ${Org}: organization admin and the gh scope admin:org needed (gh auth refresh --hostname $GhHost --scopes admin:org), or use -Repo <repository>"
}
$rc = Invoke-Wsl @('env', "RUNNER_DIR=$runnerDir", 'bash', $helper, 'config', $scopeUrl, $RunnerName, $Labels) -InputText $token
$token = $null
if ($rc -ne 0) { Fail "runner registration failed (exit $rc)" }

Step 'service'
if ((Invoke-Wsl @('bash', $helper, 'root-service', $runnerDir, $user) -User root) -ne 0) { Fail 'service start failed' }
Start-KeepAlive

Step 'tools for the workflows'
Invoke-Wsl @('bash', $helper, 'check') | Out-Null

Step 'runner status on GitHub'
$status = ''
foreach ($i in 1..12) {
    $status = & gh api --paginate $runnersApi --jq '.runners[] | select(.name == $ENV.SDLC_RUNNER_NAME) | .status'
    if ($status -eq 'online') { break }
    Start-Sleep -Seconds 5
}
if ($status -ne 'online') { Fail "runner '$RunnerName' is '$status' on GitHub, not online" }
$runnerLabels = & gh api --paginate $runnersApi --jq '.runners[] | select(.name == $ENV.SDLC_RUNNER_NAME) | [.labels[].name] | @csv'
Ok "runner online in ${scopeName}, labels: $runnerLabels"

# ---------------------------------------------------------------------------------------------------- test workflow
if (-not $TestRepo) {
    if ($Repo) { Write-Host "`nDone: runner for $Org/$Repo. Test the set-up with a second one: .\setup-runner.ps1 -Org $Org -Repo runner-check -TestRepo runner-check" -ForegroundColor Cyan }
    else { Write-Host "`nDone. Test it: .\setup-runner.ps1 -Org $Org -TestRepo runner-check" -ForegroundColor Cyan }
    exit 0
}
Step "test workflow in $Org/$TestRepo"
& gh repo view "$Org/$TestRepo" *> $null
if ($LASTEXITCODE -ne 0) {
    & gh repo create "$Org/$TestRepo" --private --description 'self-hosted runner check for the software factory' | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail "cannot create $Org/$TestRepo" }
    Ok "created $Org/$TestRepo"
}
& gh auth setup-git --hostname $GhHost | Out-Null
$tmp = Join-Path $env:TEMP "runner-check-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
& git clone -q "https://$GhHost/$Org/$TestRepo.git" $tmp 2>$null
if (-not (Test-Path $tmp)) { New-Item -ItemType Directory $tmp | Out-Null; & git -C $tmp init -q; & git -C $tmp remote add origin "https://$GhHost/$Org/$TestRepo.git" }
New-Item -ItemType Directory -Force (Join-Path $tmp '.github/workflows') | Out-Null
$wf = @'
name: runner-check
on: [push, workflow_dispatch]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - run: uname -a && head -n 2 /etc/os-release && git --version
      - uses: actions/setup-python@v7
        with:
          python-version: "3.12"
      - uses: actions/setup-node@v7
        with:
          node-version: "22"
      - run: python --version && node --version
      - name: gitleaks download (the factory's secrets check)
        run: curl -sSfL -o /dev/null https://github.com/gitleaks/gitleaks/releases/latest && echo ok
      - name: docker (app CI with containers or services)
        run: docker version --format '{{.Server.Version}}' || echo "WARNING docker not reachable"
'@
[IO.File]::WriteAllText((Join-Path $tmp '.github/workflows/runner-check.yml'), ($wf -replace "`r`n", "`n"), [Text.UTF8Encoding]::new($false))
[IO.File]::WriteAllText((Join-Path $tmp 'stamp.txt'), (Get-Date -Format o), [Text.UTF8Encoding]::new($false))
& git -C $tmp add -A
& git -C $tmp -c user.name=runner-check -c user.email=runner-check@localhost commit -q -m "runner check $(Get-Date -Format s)"
& git -C $tmp push -q origin HEAD:main
if ($LASTEXITCODE -ne 0) { Fail "push of the test workflow failed; the gh token needs the scope workflow: gh auth refresh --hostname $GhHost --scopes workflow" }
$sha = (& git -C $tmp rev-parse HEAD).Trim()
Remove-Item -Recurse -Force $tmp

Write-Host '   waiting for the run (up to 10 minutes)'
$run = $null
foreach ($i in 1..60) {
    Start-Sleep -Seconds 10
    $run = & gh run list -R "$Org/$TestRepo" --workflow runner-check.yml --commit $sha --limit 1 --json databaseId,status,conclusion | ConvertFrom-Json
    if ($run -and $run[0].status -eq 'completed') { break }
}
if (-not $run -or $run[0].status -ne 'completed') { Fail 'the test run did not finish in 10 minutes; is the runner busy, or did the job go to a GitHub-hosted runner queue?' }
$runId = $run[0].databaseId
$jobRunner = & gh api "repos/$Org/$TestRepo/actions/runs/$runId/jobs" --jq '.jobs[0].runner_name'
if ($LASTEXITCODE -ne 0) { Fail "cannot read where run $runId ran: gh api repos/$Org/$TestRepo/actions/runs/$runId/jobs" }
Write-Host "   run $runId finished: $($run[0].conclusion), job ran on '$jobRunner'"
& gh run view $runId -R "$Org/$TestRepo" --log 2>$null | Select-String -Pattern 'Linux |Python 3|v22|WARNING|ok$|^\S+\s+\S+\s+\d+\.\d+' | Select-Object -Last 12 | ForEach-Object { Write-Host "   $_" }
if ($jobRunner -ne $RunnerName) { Fail "the job ran on '$jobRunner', not on '$RunnerName': GitHub-hosted runners took it; an organization admin must disable them, or the workflows need runs-on: self-hosted" }
if ($run[0].conclusion -ne 'success') { Fail "the test job failed: gh run view $runId -R $Org/$TestRepo --log" }
Ok "self-hosted runner '$RunnerName' takes runs-on: ubuntu-latest jobs"
