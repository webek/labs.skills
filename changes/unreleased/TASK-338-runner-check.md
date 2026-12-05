---
type: Added
ids: TASK-338
---
- Self-hosted Actions runner: `sdlc/actions-runner/check-runner.ps1` checks, read-only, that the runner of a repository is registered, online, labelled `ubuntu-latest`, kept alive, and running, and that a test job lands on it; it ends with `RUNNER READY` or `RUNNER NOT READY`. The guide for people (`sdlc/GUIDE.md`, 7.4 and chapter 20) and the reference (`sdlc/REFERENCE.md`, chapters 15 and 18) now describe the runner scripts.
