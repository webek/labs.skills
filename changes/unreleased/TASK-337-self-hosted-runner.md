---
type: Added
ids: TASK-337
---
- Self-hosted Actions runner: `sdlc/actions-runner/setup-runner.ps1` (with its WSL helper `setup-runner-wsl.sh`) installs a GitHub Actions runner in WSL2 on a Windows machine and registers it with the label `ubuntu-latest` for one repository (`-Repo`, repository admin is enough) or for an organization, so the factory's workflows and the application CI run without GitHub-hosted runners. A person runs it; the steps, the registration for every new project repository, and the limits are in the new standard `sdlc/standards/self-hosted-runner.md`.
