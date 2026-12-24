---
type: Fixed
ids: TASK-451
---
- A step saved with handoff.py next ends exactly one session, also after the Stop hook sent it back, at a gate, and without open tasks; handoff.py next refuses an empty text and a runner session, and keeps the text on one line.
