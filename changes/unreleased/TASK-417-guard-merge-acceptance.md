---
type: Added
ids: TASK-417
---
- Guard: the decisions of the guard are kept as data. `sdlc/tools/tests/guard_cases/` holds 1449 commands with the guard's answer, among them all 1229 decisions asserted by the guard tests of a project whose guard had grown apart from the template's; a test checks the count and that the rules added by TASK-412 to TASK-416 stay inside the guard's time budget. `sdlc/GUARD-HANDOVER.md` lists what a person takes into such a project, the 76 decisions where the template keeps its own answer, and why.
