---
type: Fixed
ids: TASK-453
---
- state.py set-phase no longer skips a phase that is not complete, complete-phase reads the board of the main checkout and completes deployment only after G3 is approved, and a missing gate entry counts as pending.
