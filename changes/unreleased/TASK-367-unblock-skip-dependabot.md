---
type: Fixed
ids: TASK-367
---
- Benchmark: `e2e.py unblock` skips Dependabot pull requests (`dependabot/*` branches, author `app/dependabot`) unless `--include-dependabot` is given (`run-unattended.ps1 -UnblockDependabot`). Before, it merged `main` into each of them and turned on auto-merge, so every one started CI on the single self-hosted runner and major version bumps could merge unreviewed.
