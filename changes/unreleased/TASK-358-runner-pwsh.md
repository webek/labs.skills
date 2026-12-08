---
type: Fixed
ids: TASK-358
---
- The self-hosted WSL runner set-up installs PowerShell, so application CI that runs `pwsh ./run.ps1` no longer fails with exit 127 on it; `check-runner.ps1` reports a missing `pwsh`.
