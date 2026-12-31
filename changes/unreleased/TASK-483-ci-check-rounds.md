---
type: Fixed
ids: TASK-483
---
- autopilot asks the CI check again without using a round of --max-runs up. When it stops after such checks, the status, the message, and the event say that the last failure was a CI check without an answer; every error status now has a reason.
