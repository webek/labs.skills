@AGENTS.md

## Claude Code specifics

- Start or resume the factory with `/sdlc-factory`.
- Subagents in `.claude/agents/` cannot start other subagents, so orchestration always runs in the main session. Delegate one focused task per subagent and pass it the IDs and file paths it needs.
- A text-only end of turn is a report, not proof the phase is done. Check the phase's Backlog tasks (`backlog task list --labels phase:<phase> --plain`); if items are open and nothing blocks them, continue.
- Hooks in `.claude/settings.json` record sessions and subagents in `.sdlc/events/` automatically; emit the other event types yourself (`sdlc/standards/backlog.md`).
- The `PreToolUse` hook in `.claude/settings.json` blocks commands from the "Never" list. If it blocks you, do not work around it; record the need in `.sdlc/decisions-pending.md`.
