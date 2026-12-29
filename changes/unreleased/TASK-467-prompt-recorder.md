---
type: Security
ids: TASK-467
---
- The guard refuses a shell command of an agent that runs the prompt hook or human_input.py, so an agent cannot record a decision with a made-up message. Reading, editing, and testing them stays allowed. It also reads the code behind bash.exe, sh.exe, zsh.exe, and dash.exe as it does for bash.
