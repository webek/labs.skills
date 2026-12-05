---
type: Added
ids: TASK-339
---
- Benchmark: `benchmark/preflight-run.ps1` checks the machine, GitHub, and the self-hosted runner before a full run and changes nothing, and `benchmark/run-unattended.ps1` repeats `e2e.py run` after a usage limit, a round limit, or rounds without progress, then scores and packs the result, with a time-stamped log and a one-line final state in `benchmark/runs/`. `benchmark/INSTRUKCJA.md` (step 2a and step 4) and `benchmark/README.md` describe both, and the self-hosted runner for the application repositories.
