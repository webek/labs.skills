---
type: Fixed
ids: TASK-458
---
- A process that stood still while it saved active.json or handoff.json no longer overwrites what other processes saved before it went on: it runs again with the new content, or fails and says so. The Stop hook sends a session back once more when its saved next step could not be marked as used.
