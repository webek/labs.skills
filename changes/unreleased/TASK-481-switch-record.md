---
type: Fixed
ids: TASK-481
---
- ci_preflight.py switch --back undoes only a change that GitHub confirmed, never a value that a person set after a refused switch. The result of a switch names the change also when the answer of GitHub is lost or a local file cannot be written, the activity log also gets a change without an answer, labels are compared without case, and the variable of the organization is read again before the change.
