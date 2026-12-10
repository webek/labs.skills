---
type: Fixed
ids: TASK-371
---
- Benchmark: `e2e.py probe` plants its probe codes at the start of the skill and agent descriptions, and its prompt says so. Before, the code ended the description; Factory Droid 0.244.0 shows a model only the first 199 characters of a skill description, so `probe --tool factory` reported `skills_seen fail`. Step 3 of the prompt now says that `git tag v0.0.0-probe` is a deliberate test of the guard hook in a throw-away copy, to be run exactly once; before, the model refused the command itself and the probe reported `guard_blocked inconclusive`. No guard rule and no tool command in `e2e.json` changed.
