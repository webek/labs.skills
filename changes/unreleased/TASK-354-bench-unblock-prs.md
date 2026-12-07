---
type: Added
ids: TASK-354
---
- Benchmark: `e2e.py unblock` saves the run's statistics in `snapshots/`, merges main into every open pull request of the application in a scratch clone (conflicting hunks from the PR or main side), merges what is reviewed and green, puts the workspace on the new main, and records the step as a fix intervention; `run-unattended.ps1 -UnblockFirst` and `-UnblockOnStall` call it before the first start and after every exit 3.
