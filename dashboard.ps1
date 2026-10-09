# Factory dashboard launcher. Wraps sdlc/tools/dashboard.py; design: sdlc/dashboard/DESIGN.md
[CmdletBinding()]
param(
    [Parameter(Position = 0)][ValidateSet('up', 'dev', 'doctor', 'help')]
    [string]$Command = 'up',
    [int]$Port = 4317,
    [switch]$NoOpen
)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Fail([string]$m) { Write-Host "xx $m" -ForegroundColor Red; exit 1 }

function Get-Python {
    if (Get-Command python -ErrorAction SilentlyContinue) { return , @('python') }
    if (Get-Command py -ErrorAction SilentlyContinue) { return , @('py', '-3') }
    Fail 'Python 3.12+ not found (install from https://www.python.org)'
}

$py = Get-Python
$exe = $py[0]
$pyArgs = @($py | Select-Object -Skip 1) + @('sdlc/tools/dashboard.py')

switch ($Command) {
    'up' {
        $pyArgs += @('up', '--port', $Port)
        if ($NoOpen) { $pyArgs += '--no-open' }
    }
    'dev' { $pyArgs += @('dev', '--port', $Port) }
    'doctor' { $pyArgs += 'doctor' }
    default {
        @'
Usage: .\dashboard.ps1 [command] [-Port 4317] [-NoOpen]
  up      install on first run, build the UI when changed, start, open browser (default)
  dev     dashboard development: Vite with live reload + API server
  doctor  check required tools and project setup
Stop the dashboard with Ctrl+C.
'@ | Write-Host
        exit 0
    }
}

& $exe @pyArgs
exit $LASTEXITCODE
