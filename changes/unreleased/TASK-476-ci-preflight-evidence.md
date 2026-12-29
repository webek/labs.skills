---
type: Fixed
ids: TASK-476
---
- ci_preflight.py check counts only a used-up budget for all of GitHub Actions or for the runner in use, looks for a refusal in every job of a run, ignores the free runs of Dependabot and Pages, and reads at most five reasons. When GitHub does not answer about them, the test run decides.
