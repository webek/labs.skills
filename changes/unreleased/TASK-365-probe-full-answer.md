---
type: Fixed
ids: TASK-365
---
- Benchmark: `e2e.py probe|run --tool claude` starts Claude Code with `--output-format stream-json --verbose` and reads everything the session said. Before, only the last text block was read (`result` of `--output-format json`), so `probe` reported `skills_seen fail` and `agents_seen fail` when the model gave the probe codes before it ran the commands. A usage limit is now looked for in the session's own text and stderr, not in the raw stream, whose `rate_limit_event` lines appear in every session.
