# Dot-sourced by check-runner.ps1, setup-runner.ps1, benchmark/preflight-run.ps1 and run-unattended.ps1: which WSL distro holds the
# runner when -Distro is not given, and which wsl.exe process keeps exactly that distro alive.
$env:WSL_UTF8 = '1'  # wsl.exe prints its own messages (errors, -l) in UTF-8 instead of UTF-16

function Test-KeepAlive([string]$Name) {
    # the hidden `wsl.exe -d <name> --exec sleep infinity` of this distro; 'Ubuntu' must not match 'Ubuntu-24.04'
    $pattern = '(^|\s)-d\s+"?' + [regex]::Escape($Name) + '"?(\s|$)'
    @(Get-CimInstance Win32_Process -Filter "Name='wsl.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match 'sleep infinity' -and $_.CommandLine -match $pattern })
}

function Resolve-RunnerDistro([string]$Explicit) {
    # -Distro, else the distro a keep-alive already runs, else the WSL default distro (not Docker Desktop's), else Ubuntu
    if ($Explicit) { return [pscustomobject]@{ Name = $Explicit; Source = 'parameter' } }
    foreach ($p in @(Get-CimInstance Win32_Process -Filter "Name='wsl.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match 'sleep infinity' })) {
        if ($p.CommandLine -match '(?:^|\s)-d\s+"?([^\s"]+)"?\s') { return [pscustomobject]@{ Name = $Matches[1]; Source = 'keep-alive' } }
    }
    $lxss = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss'
    $id = (Get-ItemProperty $lxss -ErrorAction SilentlyContinue).DefaultDistribution
    if ($id) {
        $name = (Get-ItemProperty (Join-Path $lxss $id) -ErrorAction SilentlyContinue).DistributionName
        if ($name -and $name -notlike 'docker-desktop*') { return [pscustomobject]@{ Name = $name; Source = 'WSL default' } }
    }
    [pscustomobject]@{ Name = 'Ubuntu'; Source = 'fallback' }
}
