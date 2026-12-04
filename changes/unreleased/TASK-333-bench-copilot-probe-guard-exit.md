---
type: Fixed
ids: TASK-333
---
- Hooks: on Windows the generated GitHub Copilot hook command (`powershell` in `.github/hooks/sdlc.json`) passes on the exit code of `hook.ps1`, so a command the guard blocks reaches Copilot as exit 2 with the guard's reason instead of `Denied by preToolUse hook (hook errored)`; when `hook.ps1` cannot run, the command still exits 1 and the call stays denied.
- Benchmark: the workspace of `run` and `probe` no longer takes over `.sdlc/` runtime state committed in the factory checkout (an old `session.start` event made `hooks_ran` pass without hooks and failed two selftest rows); `probe` no longer shows `skills_seen` and `agents_seen` as `inconclusive` because Copilot's loader events name the skill and agent files (only the session's tool calls and transcript count), and `guard_blocked` has the new result `hook-errored`; a failing probe row of the selftest names its false conditions.
