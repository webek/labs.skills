---
type: Security
ids: TASK-416
---
- Guard: a shell command may no longer write a file that only factory tools or people write (`.sdlc/state.json`, `.sdlc/flow.json`, `.sdlc/events/`, `docs/traceability.md`, the generated harness folders, the guard's own files): a redirect, `cp`, `mv`, `tee`, `Set-Content`, a download over the file, `truncate`, `dd`, `sed -i`, `perl -i`, and Python code that writes it are refused, as the file tools already were. An in-place edit of the guard's own files (`sed -i ... sdlc/tools/hook.sh`) is refused too. `sdlc/tools/sync_adapters.py` and `sdlc/harnesses.json` are now changed only by people (agents propose a patch). Paths are compared without letter case. Reading these files and running the factory tools stay allowed.
