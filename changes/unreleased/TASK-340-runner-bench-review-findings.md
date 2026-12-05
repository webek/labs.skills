---
type: Fixed
ids: TASK-340
---
- Self-hosted Actions runner: `setup-runner.ps1` and `check-runner.ps1` in `sdlc/actions-runner/` read every page of the runner, runner group, and group repository lists; before, the set-up could remove a working registration where more than 100 runners exist, and beyond 30 the runner was not found. `-FixGroup` reads the Default group before and after its update and warns when another setting changed, the set-up stops before the download when the runner folder holds another registration (the repository `a/b` and the organization `a-b` share a folder name), a failed jobs or group repositories call is reported as such, and the `-FixGroup` hint of the check names `-Org`.
- Benchmark: `benchmark/run-unattended.ps1` writes its log and its result file as UTF-8 without a byte order mark under Windows PowerShell 5.1 too, and its log names the configured number of rounds without progress (`limits.stalled_rounds` in `benchmark/e2e.json`). `e2e.py selftest` now checks that every PowerShell script of the repository is ASCII and parses in the installed PowerShells, and runs the wrapper against a stand-in.
