---
type: Added
ids: TASK-444
---
- python sdlc/tools/ci_preflight.py switch lets an agent move CI of a private repository to its self-hosted runner while GitHub refuses hosted jobs for billing; switch --back undoes it. Pull requests from forks must not start workflows there.
