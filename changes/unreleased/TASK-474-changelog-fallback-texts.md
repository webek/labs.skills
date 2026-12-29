---
type: Fixed
ids: TASK-474
---
- changelog.py check asks no fragment for a pull request that changes only task specs. The standards say that CI does not run this check, and AGENTS.md says that Codex and Copilot need their own model switch when the frontier model is unavailable.
