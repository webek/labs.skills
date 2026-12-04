---
type: Fixed
ids: TASK-334
---
- Hooks: under GitHub Copilot the guard's refusal now reaches the agent: with `SDLC_PLATFORM=copilot` (set by `.github/hooks/sdlc.json`) `guard_command.py` also prints its reason on stdout as Copilot's decision JSON (`{"permissionDecision": "deny", "permissionDecisionReason": "Blocked by factory guard: …"}`), and so do `hook.sh` and `hook.ps1` when they refuse themselves (no Python 3.11+, the guard failed); before, the agent saw only `Denied by preToolUse hook: hook exited with code 2`. Exit code 2 and stderr are unchanged, an allowed call prints nothing, and the other platforms get no stdout.
- Benchmark: `probe` has the new `guard_blocked` result `denied-without-reason` for Copilot's denial `hook exited with code 2` without the guard's reason (the check still passes only on the guard's own message); `benchmark/README.md` lists `hook-errored` and `denied-without-reason`.
