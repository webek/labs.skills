---
type: Fixed
ids: TASK-350
---
- Hooks under GitHub Copilot CLI: every hook command of `.claude/settings.json` and of the role frontmatter in `.claude/agents/` sets `SDLC_HOOK_SOURCE=claude`, so a hook that Copilot runs from there records nothing (TASK-349); the copy from `.github/hooks/sdlc.json` handles the event: one presence claim and session event, one record of a typed decision, one Stop check, no intent check through the Claude CLI. The generated hooks of `.github/hooks/sdlc.json`, `.factory/hooks.json` and `.codex/hooks.json` set their own value (`github`, `factory`, `codex`), so an inherited `claude` never mutes them. The sh part of the guard command ends with exit 2 when `hook.sh` or the repository root is missing (it ended with 127, which Claude Code does not treat as a block). `sdlc/REFERENCE.md` now states the execution policy `hook.ps1` needs under Copilot, that the model router does not run under PowerShell, and why the PowerShell profile must stay off.
