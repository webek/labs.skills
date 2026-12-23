---
type: Changed
ids: TASK-450
---
- The developer roles run each check once and repeat it only after a change, except for risky changes and bugs that are hard to reproduce; a test or check script that looks wrong is reported, never changed to make it pass.
