---
type: Fixed
ids: TASK-452
---
- handoff.json is written under a lock and in one step: sessions that stop or save a note at the same moment lose no note, and one saved next step ends one session. The lock of .sdlc/active.json no longer gives up on Windows while another process deletes the lock file. When another program holds one of the two files open, its content is no longer lost: the command fails and says so.
