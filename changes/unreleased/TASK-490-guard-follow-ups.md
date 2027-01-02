---
type: Security
ids: TASK-490
---
- Guard: a redirect is read as PowerShell reads it too, and a command is read without PowerShell's escape character, so a person's command is refused when `*` stands before a redirect operator inside it (`*>&1` between `gh pr` and `merge`), when a flag follows a word that ends with an operator behind an assignment (`-b x>` or `-b 12>` before `--admin`), and when a backtick stands inside the program's name or before a flag. Too many options with empty arguments behind a wrapper such as `sudo` get the guard's sentence instead of a traceback. The guard's time tests time eight small checks next to one large check, so load on the computer no longer fails them.
