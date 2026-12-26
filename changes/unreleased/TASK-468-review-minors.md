---
type: Fixed
ids: TASK-468
---
- state.py treats an empty gate or phase entry like a missing one, set-phase and complete-phase name an unknown phase or an invalid gate entry instead of ending in a traceback, and the usage report names the models without a price, which it counts as $0.
