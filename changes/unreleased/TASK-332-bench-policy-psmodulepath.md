---
type: Fixed
ids: TASK-332
---
- Benchmark: on Windows `check --tool copilot` no longer shows the Windows PowerShell policy as `unreadable` when it is started from PowerShell 7: it reads the policy with an environment without the inherited `PSModulePath`, with which Windows PowerShell 5.1 could not load `Get-ExecutionPolicy`.
