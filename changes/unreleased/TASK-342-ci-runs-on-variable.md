---
type: Added
ids: TASK-342
---
- Runner label of all CI from one variable: every job of `.github/workflows/sdlc-checks.yml`, `backport.yml`, and `release-tag.yml` has `runs-on: ${{ vars.SDLC_RUNS_ON || 'ubuntu-latest' }}`. Without the repository or organization variable `SDLC_RUNS_ON` nothing changes; with `SDLC_RUNS_ON=self-hosted` all CI of a project runs on its self-hosted runner and no workflow file changes. `sdlc/tools/tests/test_workflows.py` fails on a `runs-on` line with a literal `ubuntu` label, also in the workflows a project adds. Standard: `sdlc/standards/self-hosted-runner.md`, section The variable `SDLC_RUNS_ON` (TASK-342).
