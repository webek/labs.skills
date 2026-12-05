---
type: Fixed
ids: TASK-336
---
- Hooks on Windows (GitHub Copilot through `hook.ps1`): the hook payload is read as UTF-8 whatever the console code page, so a command or a file path with Polish letters reaches the guard and the other hook scripts unchanged; under code page 852 or 1250 they arrived re-coded (`zażółć` as `za┼╝├│┼é─ç`), in Windows PowerShell 5.1 and in pwsh 7.
