---
type: Fixed
ids: TASK-484
---
- A decision on a gate or a checkpoint made while an autopilot round runs starts a round that applies it unless the run ends with that round, also when nothing else is left, only blocked tasks are, or the round ended at a limit; one such round in a row does not count as stalled. When the wait for answers fails, autopilot stops with the status stopped and the exit code as its reason instead of starting rounds. A program error or a wrong configuration ends with the status stopped and its reason, a second Ctrl+C no longer interrupts the clean-up, a dry run writes no status, and a state.json whose checkpoints are no list of objects no longer ends the run with a traceback.
