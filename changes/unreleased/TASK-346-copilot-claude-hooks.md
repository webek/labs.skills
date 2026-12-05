---
type: Fixed
ids: TASK-346
---
- Hooks on Windows (GitHub Copilot CLI): every factory hook command of `.claude/settings.json` and of the role frontmatter in `.claude/agents/` now runs the same hook in sh and in PowerShell (`claude_hook_command` in `sync_adapters.py`). Copilot CLI also runs the hooks of `.claude/settings.json` ("repo settings"), in PowerShell on Windows, where the sh-only command exited 1, so Copilot denied every tool call as "hook errored", the allowed ones too. Under Claude Code with Git Bash, on Linux and macOS the same `hook.sh` call runs as before; Claude Code on Windows without Git Bash now runs the guard through `hook.ps1`. `sync_adapters.py --check` reports a settings hook in another form.
