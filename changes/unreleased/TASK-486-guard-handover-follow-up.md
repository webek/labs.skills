---
type: Changed
ids: TASK-486
---
- Guard hand-over: `sdlc/GUARD-HANDOVER.md` is measured against the newer guard tests of the project (24 more decisions as data in `guard_cases/TASK-486-project-guard.json`, 1253 in all), keeps Codex and autopilot stopped until its last step, has open work branches take the new `main` first, and names two `git diff` commands that show what is new when the project moves again. `test_guard_merge.py` counts only the case files of the project's tests, so a case file of another task needs no entry there.
