---
type: Fixed
ids: TASK-362
---
- Benchmark: `e2e.py probe|run --tool claude` starts Claude Code with `--setting-sources project`, so a session loads the settings and skills of the factory copy only. Before, a personal skill of the same name (`~/.claude/skills/sdlc-factory`) replaced the workspace's skill and a long list of personal skills left the factory's skills without descriptions, so `probe` reported `skills_seen fail` and a run would have measured the person's set-up; the help line of that failure now names the cause, and the documentation says that an untrusted workspace drops only `permissions.allow`, not the deny rules or the hooks.
