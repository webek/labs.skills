---
type: Fixed
ids: TASK-349
---
- Hooks under GitHub Copilot CLI: a hook of `.claude/settings.json` that Copilot runs (`SDLC_HOOK_SOURCE=claude` and a payload with `timestamp` but no `transcript_path`, `events.duplicate_hook`) no longer records or prints anything in `events.py`, `human_input.py`, `stop_check.py` and `model_route.py`, because Copilot runs the same hook from `.github/hooks/sdlc.json`: one presence claim and session event, one record of a typed decision, one Stop check, no intent check through the Claude CLI. The guard still decides in every source. The `.claude` hook commands set the marker from TASK-350 on.
