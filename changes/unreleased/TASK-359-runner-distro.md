---
type: Fixed
ids: TASK-359
---
- The self-hosted runner scripts find the runner's WSL distro (the running keep-alive, else the WSL default distro) when `-Distro` is not given, instead of assuming `Ubuntu`. `check-runner.ps1` no longer reports a false `FAIL` for the runner service on a distro such as `Ubuntu-24.04`, no longer reports the `wsl.exe` error text as the Docker or `pwsh` version, and shows which distro it checked.
