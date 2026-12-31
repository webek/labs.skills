---
type: Fixed
ids: TASK-472
---
- autopilot does not count sleeping until a limit resets as a round, runs up to 500 rounds by default, and goes on when a released project returns to an earlier phase. It stops with an error when a reset is more than 8 days away, when one harness meets 13 limits without a productive round, and when .sdlc/state.json is damaged, has no known phase, or has a gate or phase entry that is no object. A limit without a reset time is tried again after 30 minutes, then after twice as long each time, at most a day; a known reset is waited for, from the second limit in a row for at least that long. A read of state.json that fails is tried once more after two seconds.
