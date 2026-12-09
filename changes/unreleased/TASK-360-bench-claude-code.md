---
type: Added
ids: TASK-360
---
- Benchmark: `e2e.py check|probe|run|score|pack|report --tool claude` runs Claude Code as the third tool (`claude -p` with `--permission-mode acceptEdits` and an allow-list of tools, never with the checks switched off); usage comes per model from the JSON result (`modelUsage`) and Claude Code's own `total_cost_usd` is the tool unit; the main session runs on `claude-opus-5-5` while subagents keep the models of their role files; `probe` asks a tool without a help subcommand only for `--help`, and a session no longer inherits the session variables of the harness that started `e2e.py`.
