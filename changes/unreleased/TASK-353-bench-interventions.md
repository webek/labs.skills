---
type: Added
ids: TASK-353
---
- Benchmark: `e2e.py note --type hint|fix --reason … --action …` records a person's manual step in a run (a hint to the agent or a fix by hand, such as rebasing conflicting PRs after exit 3) in `decisions.jsonl`; `status` counts them and the comparison report shows hints / fixes per run and lists each one. `benchmark/INSTRUKCJA.md` and `benchmark/README.md` describe when and how to record them.
