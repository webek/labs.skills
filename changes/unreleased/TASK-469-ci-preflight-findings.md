---
type: Fixed
ids: TASK-469
---
- python sdlc/tools/ci_preflight.py check reads every page of variables and runners, names the lists it may not read instead of calling the runner missing, refuses a value of SDLC_RUNS_ON that is not one runner label, knows that GitHub Enterprise Server has no hosted runners, and says when gh has no access to the repository.
