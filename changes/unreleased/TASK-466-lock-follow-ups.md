---
type: Fixed
ids: TASK-466
---
- A session ends when the Stop hook cannot save how often it sent it back, a command in WSL waits for a lock that a Windows process is just removing instead of failing, and the activity log keeps the event of a hook that is ended while it waits for a lock.
