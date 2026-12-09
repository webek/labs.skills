# Local run script. Contract: sdlc/standards/run-script.md
# Adapt the functions marked STACK to the technology chosen in the architecture ADRs.
[CmdletBinding()]
param(
    [Parameter(Position = 0)][ValidateSet('setup', 'dev', 'test', 'lint', 'seed', 'reset', 'stop', 'help')]
    [string]$Command = 'help',
    [switch]$Yes
)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$RequiredTools = @('git', 'docker')        # STACK: add runtimes, e.g. node, dotnet, python
$AppUrls = 'http://localhost:8080'         # STACK: printed by 'dev'
$DemoLogin = 'demo@example.com / Demo123!demo'

function Info([string]$m) { Write-Host "==> $m" -ForegroundColor Cyan }
function Fail([string]$m) { Write-Host "xx $m" -ForegroundColor Red; exit 1 }
function Invoke-Native([scriptblock]$b) { & $b; if ($LASTEXITCODE -ne 0) { Fail "command failed: $b" } }

function Import-Env {
    if (-not (Test-Path .env)) { Copy-Item .env.example .env; Info 'created .env from .env.example' }
    # A variable already set in the environment wins (as in docker compose): CI sets COMPOSE_PROJECT_NAME and ports.
    foreach ($line in Get-Content .env) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$' -and
            $null -eq [Environment]::GetEnvironmentVariable($Matches[1], 'Process')) {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim('"'), 'Process')
        }
    }
}

function Test-Prereqs {
    $missing = @($RequiredTools | Where-Object { -not (Get-Command $_ -ErrorAction SilentlyContinue) })
    docker compose version *> $null
    if ($LASTEXITCODE -ne 0) { $missing += 'docker-compose-plugin' }
    if ($missing.Count -gt 0) { Fail "missing tools: $($missing -join ', ') (see README.md#prerequisites)" }
}

function Start-Infra { if (Test-Path docker-compose.yml) { Invoke-Native { docker compose up -d --wait } } }

function Install-Deps { }   # STACK: npm ci / dotnet restore / pip install -r requirements.txt
function Invoke-Migrate { } # STACK: apply database migrations
function Invoke-Seed { }    # STACK: load synthetic demo data (never real personal data)
function Start-Apps { }     # STACK: start all app parts with hot reload; wait for health endpoints
function Invoke-Tests { }   # STACK: unit + integration + acceptance; exit non-zero on failure
function Invoke-Lint { }    # STACK: format check, lint, type check
function Stop-Apps { }      # STACK: stop app processes started by Start-Apps

function Invoke-Setup { Test-Prereqs; Import-Env; Install-Deps; Start-Infra; Invoke-Migrate; Invoke-Seed; Info 'setup complete' }

switch ($Command) {
    'setup' { Invoke-Setup }
    'dev' { Import-Env; Start-Infra; Start-Apps; Info "ready: $AppUrls  (demo: $DemoLogin)" }
    'test' { Import-Env; Start-Infra; Invoke-Tests }
    'lint' { Invoke-Lint }
    'seed' { Import-Env; Start-Infra; Invoke-Seed }
    'stop' { Stop-Apps; if (Test-Path docker-compose.yml) { docker compose stop }; Info 'stopped' }
    'reset' {
        if (-not $Yes -and (Read-Host 'Delete local volumes and data, then run setup? [y/N]') -notmatch '^[yY]$') { exit 1 }
        Stop-Apps
        if (Test-Path docker-compose.yml) { Invoke-Native { docker compose down -v } }
        Invoke-Setup
    }
    default {
        @'
Usage: .\run.ps1 <command>
  setup   check prerequisites, install, start infrastructure, migrate, seed
  dev     start everything in development mode and print URLs
  test    run all automated tests
  lint    format check, lint, type check
  seed    reload synthetic demo data
  reset   delete local data and run setup again (-Yes to skip confirmation)
  stop    stop application and infrastructure
'@ | Write-Host
    }
}
