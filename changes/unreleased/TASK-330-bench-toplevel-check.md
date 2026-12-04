---
type: Fixed
ids: TASK-330
---
- Benchmark: before every session `run` and `probe` also check that `git rev-parse --show-toplevel` of the workspace resolves to the workspace itself and refuse to start when a setting of its `.git/config` (`core.worktree`, `core.bare`) would send the tools' hook commands to another folder or to none while the fingerprinted hook and guard files stay intact.
