---
type: Fixed
ids: TASK-457
---
- presence.py use, claim, and release fail when active.json could not be saved, instead of reporting success. A lock left by a killed process delays the hooks for 3 seconds at most instead of 10, a runner session that could not check in tries again, and only a file that is in use leads to the advice to run the command again.
