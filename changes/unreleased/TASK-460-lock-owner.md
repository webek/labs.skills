---
type: Fixed
ids: TASK-460
---
- active.json and handoff.json are written only under their lock. A command that does not get it within 4 seconds fails and says so instead of writing anyway, hooks skip their update, and a process removes only its own lock or a lock older than 3 seconds (on Windows only when its process has ended).
