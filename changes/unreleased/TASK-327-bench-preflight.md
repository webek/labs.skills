---
type: Fixed
ids: TASK-327
---
- Benchmark: `check` fails, and `run`, `probe`, and `selftest` stop with the fix, when the factory checkout's `HEAD` commit lacks the factory files (they copy `HEAD`, not the working tree); on Windows `check --tool copilot` fails for a Windows PowerShell 5.1 execution policy that blocks the factory hooks and prints the command that fixes it.
