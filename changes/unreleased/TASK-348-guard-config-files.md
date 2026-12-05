---
type: Security
ids: TASK-348
---
- Guard: agents can no longer write, move, or delete the files a harness reads hooks, the hooks-off switch (`disableAllHooks`, `hooksDisabled`), or permissions from: `.claude/settings.local.json` (Claude Code applies it over `.claude/settings.json`, and GitHub Copilot CLI reads its hooks and `disableAllHooks` too), `.github/copilot/settings.json` and `settings.local.json`, `~/.claude/settings.json`, `~/.copilot/settings.json`, `~/.copilot/hooks/*.json`, `~/.copilot/permissions-config.json`, the settings and hooks files of `.factory/` and `.codex/` in the home folder, the PowerShell profile, and the guard's own launchers. This holds for the file tools, shell redirects, `tee`, `cp`/`mv`/`Copy-Item`/`Set-Content`, `rm`/`del`/`Remove-Item`, and `copilot config KEY VALUE`. A scratch copy below `.sdlc/runs/` stays editable for owner patches.
