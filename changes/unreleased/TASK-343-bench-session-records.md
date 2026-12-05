---
type: Fixed
ids: TASK-343
---
- Benchmark: `e2e.py run` no longer stops with `KeyError: 'n'` after the first Copilot round. Copilot's usage file `sessions/NNN.usage.json` was read as a round summary by the metrics and counted as a round on a resume; only `sessions/NNN.json` are rounds now. A run stopped by this error continues with the same command after `git pull`.
