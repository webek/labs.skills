---
type: Security
ids: TASK-480
---
- The guard refuses a gate decision of an agent in every order of its options, and state.py init no longer has --force, so init never replaces recorded decisions. The guard also checks the command behind run_capture.py like the command alone, reads python -c and -m with an attached value and commands behind source and winpty, and no longer refuses continued lines that only name human_input.py.
