---
type: Fixed
ids: TASK-370
---
- Factory tests: three guard tests of TASK-357 failed in every CI run on `main` because their expected refusal depended on the branch the tests ran from; on `main` the guard answered with the rule for pushing to `main` first. The tests now give the guard a work branch, so they pass on any checkout. The guard is unchanged.
