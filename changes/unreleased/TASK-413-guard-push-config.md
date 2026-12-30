---
type: Security
ids: TASK-413
---
- Guard: git takes no configuration that changes where a push goes from the command line or the environment. Refused: `git -c` and `git --config-env` with a push, remote, branch, url, or include key before `push`; `git config` that stores such a key (reading and unsetting stay allowed); and the variables `GIT_CONFIG`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM`, `GIT_CONFIG_KEY_<n>`, and `GIT_CONFIG_PARAMETERS` set in any form (an assignment before the command, `export`, `env`, PowerShell `$env:`, `Set-Item`, `Copy-Item`, `[Environment]::SetEnvironmentVariable`), also the hooks path given that way. The two hatch variables of the factory are refused in any letter case. `git push -u origin feature/...`, `git config --get`, and `git config user.email` stay allowed.
