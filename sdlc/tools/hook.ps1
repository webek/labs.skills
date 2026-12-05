# Runs a factory hook from PowerShell (GitHub Copilot on Windows). Same contract as hook.sh:
#   hook.ps1 guard [--only-write <prefix>...]   fails CLOSED (exit 2) if Python cannot run
#   hook.ps1 events | stop | prompt | usage     fail OPEN, never block the agent
# Python 3.11+ is required: every script starts with -P, so a module planted next to it or in the working
# directory never replaces the standard library.
param(
    [Parameter(Position = 0)][string]$Kind,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest = @()
)
$env:PYTHONUTF8 = '1'
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$py = $null
foreach ($candidate in @(@('python3'), @('python'), @('py', '-3'))) {
    if (Get-Command $candidate[0] -ErrorAction SilentlyContinue) {
        $prefix = @($candidate | Select-Object -Skip 1)
        & $candidate[0] @prefix -P -c "import sys; sys.exit(sys.version_info < (3, 11))" *> $null
        if ($LASTEXITCODE -eq 0) { $py = $candidate; break }
    }
}
# The payload is UTF-8. [Console]::In would decode it with the console input code page (852 on Polish Windows)
# and re-code every non-ASCII character; setting [Console]::InputEncoding instead leaves the console in 65001.
$payload = [IO.StreamReader]::new([Console]::OpenStandardInput(), [Text.UTF8Encoding]::new($false)).ReadToEnd()
$scripts = @{ guard = 'guard_command.py'; events = 'events.py'; stop = 'stop_check.py'; prompt = 'human_input.py'; usage = 'usage.py' }
if (-not $scripts.ContainsKey($Kind)) { [Console]::Error.WriteLine("hook.ps1: unknown hook '$Kind'"); exit 0 }
if (-not $py) {
    if ($Kind -ne 'guard') { exit 0 }
    [Console]::Error.WriteLine('Blocked by factory guard: Python 3.11+ not found, so the command cannot be checked.')
    exit 2
}
$arguments = @($py | Select-Object -Skip 1) + @('-P', (Join-Path $PSScriptRoot $scripts[$Kind]))
$arguments += if ($Kind -in @('events', 'usage')) { @('hook') } else { $Rest }
# The script's stdout (a decision as JSON) goes straight to the platform.
$payload | & $py[0] @arguments
$rc = $LASTEXITCODE
if ($Kind -ne 'guard') { exit 0 }
if ($rc -eq 0) { exit 0 }
if ($rc -ne 2) { [Console]::Error.WriteLine("Blocked by factory guard: the guard failed (exit $rc).") }
exit 2
