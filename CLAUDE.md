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

Runner task sessions (`SDLC_RUNNER_TASK` set) skip the Backlog.md instructions below: they work on one task spec and do not touch the board.

<!-- BACKLOG.MD GUIDELINES START -->
<!-- backlog.md-instructions-version: 1.53.0 -->
<CRITICAL_INSTRUCTION>

## Backlog.md Workflow

This project uses Backlog.md for task and project management.

**At the beginning of each conversation in this project, run `backlog instructions overview` before answering or taking action. Re-read it only if you have not read it yet in the current conversation.**

Use the overview to decide whether to search, read, create, or update Backlog tasks.

Before task lifecycle actions, read the matching detailed guide:
- `backlog instructions task-creation` before creating or splitting tasks
- `backlog instructions task-execution` before planning, changing status or assignee, adding a plan or implementation notes, or implementing task work
- `backlog instructions task-finalization` before checking acceptance criteria, writing final summaries, or moving tasks to terminal statuses

Use `backlog <command> --help` before running unfamiliar commands. Help shows options, fields, and examples.

Do not edit Backlog task, draft, document, decision, or milestone markdown files directly. Use the `backlog` CLI so metadata, relationships, and history stay consistent.

</CRITICAL_INSTRUCTION>
<!-- BACKLOG.MD GUIDELINES END -->
