---
type: Fixed
ids: TASK-331
---
- Hooks: every Python interpreter a factory hook starts now runs with `-P` (the generated Factory Droid command in `.factory/hooks.json`, `hook.sh`, `hook.ps1`, `hook.py`), so a module planted in the hook's working directory or next to the hook scripts (`subprocess.py`, `json.py`) no longer replaces the standard library and, with it, the guard; hooks need Python 3.11 or newer (was 3.10).
