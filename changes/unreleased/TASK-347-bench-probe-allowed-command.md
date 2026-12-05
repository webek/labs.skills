---
type: Fixed
ids: TASK-347
---
- Benchmark: `e2e.py probe` also runs a command the guard allows (`git config --get sdlc.probe`, which prints a fresh value the probe writes into the workspace's git config) and reports it in a new check `allowed_ran`: `ok` when the model quotes the value, `hook-errored` when a preToolUse hook failed on it (for example the `.claude/settings.json` hooks that GitHub Copilot CLI runs in PowerShell on Windows, TASK-346), `fail` when a hook denied it, `inconclusive` otherwise. The probe used to run only `git tag`, which the guard denies first, so hooks that denied every call went unnoticed. `preflight-run.ps1` requires all five probe checks.
