@AGENTS.md

## Claude Code specifics

- Start or resume the factory with `/sdlc-factory`.
- Orchestration always runs in the main session. The role subagents in `.claude/agents/` have no `Agent` tool in their `tools` lists, and `.claude/settings.json` sets `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, so no subagent starts another one. Delegate one focused task per subagent and pass it the IDs and file paths it needs.
- The `developer` subagent runs in its own git worktree (`isolation: worktree`, branched from `main`), so parallel developers never share a checkout. Factory tools write `.sdlc/` state and events to the main checkout from any worktree.
- A text-only end of turn is a report, not proof the phase is done. The `Stop` hook (`sdlc/tools/stop_check.py`) sends you back to work while the phase has open tasks without `blocked`/`needs-decision`; label what waits for a person.
- Hooks in `.claude/settings.json` (all through `sdlc/tools/hook.sh`):
  - `PreToolUse` guard on Bash, PowerShell, Edit, and Write blocks the "Never" list, direct edits of tool-owned files (`.sdlc/state.json`, generated docs, task files), and human-only actions. It fails closed: without Python nothing runs. If it blocks you, do not work around it; record the need in `.sdlc/decisions-pending.md`.
  - `UserPromptSubmit` records decisions the human types (`G1 approved`, `CP-004 accepted`, `Q-003: A`) before you see the message; do not record them again.
  - `SessionStart`, `SessionEnd`, `SubagentStart`, `SubagentStop` record activity in `.sdlc/events/`; emit the other event types yourself (`sdlc/standards/backlog.md`).
