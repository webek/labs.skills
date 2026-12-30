---
type: Fixed
ids: TASK-479
---
- A busy runner or one bad test run no longer stops autopilot: ci_preflight.py is ready while a runner works on a job, and answers unknown instead of blocked when the next test run can be green, so autopilot tries again before it stops. A workflow without a state, a git remote on another host or with unusual characters, and a result file that another process has open no longer lead to a wrong answer.
