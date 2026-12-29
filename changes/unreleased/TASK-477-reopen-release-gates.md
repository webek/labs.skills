---
type: Fixed
ids: TASK-477
---
- When a released project goes back to an earlier phase, state.py opens gates G2 and G3 again (status reopened), so a new release needs new reports and new decisions of a person. The earlier decisions stay in .sdlc/state.json under earlier. A project that went back before this rule existed gets the same when it next enters a phase. The dashboard shows such a gate without a decision.
