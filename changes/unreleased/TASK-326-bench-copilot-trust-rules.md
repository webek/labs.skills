---
type: Fixed
ids: TASK-326
---
- Benchmark: Copilot CLI sessions trust the workspace folder for the session (`--trust-folder`), so the factory hooks and guard load; allow rules are `shell(<cmd>:*)`, so commands with arguments are no longer denied; the tool's usage statistics file is kept as `sessions/NNN.usage.json`; `probe` names an untrusted folder and a denial by the tool's own permissions; a session is refused when `COPILOT_ALLOW_ALL` is set in the terminal or in `tools.<tool>.env`. Requires Copilot CLI 1.0.120.
