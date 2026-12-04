---
type: Fixed
ids: TASK-329
---
- Benchmark: before every session `run` and `probe` compare the workspace's hook and guard files (hook configuration of every harness, `sdlc/tools/hook.*`, `sdlc/tools/guard_command.py`) with the SHA-256 recorded when the workspace was prepared (`hook-hashes.json` in the results folder) and refuse to start when one changed, disappeared, or was added; every session records its `session.start` events (`session_starts`), and the report counts the sessions in which the factory hooks did not run; `--remote` no longer accepts `.` or `..` as owner or repository name.
