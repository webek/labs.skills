---
type: Fixed
ids: TASK-473
---
- ci_preflight.py lets the test run decide when the label may be a larger GitHub-hosted runner, links the runner settings of the organization for its runners, and escapes runner names in --json. When the answer to a change of SDLC_RUNS_ON is no JSON, it now names and logs that change.
