---
type: Fixed
ids: TASK-351
---
- Guard: text that only names a guarded command is no longer refused. The command patterns (`terraform apply`, `npm publish`, `SDLC_SPEC_GATE`, ...) skip the messages of `git commit`/`tag`/`notes`/`merge` and `gh pr`/`issue` (`-m`, `--body`, `--title`) and heredoc text that goes to such a command, `cat`, or `tee`; the PowerShell tool's commands are read with PowerShell quoting, where a backtick is an escape character, not a command substitution. Everything the shell runs is still checked, now also `$(...)` in a heredoc with an unquoted tag, `bash -c "echo \$(...)"`, a heredoc piped into a shell, and PowerShell `@(...)`, typographic quotes, and backtick line continuations. A refusal found inside `$(...)` or backticks now says that the shell runs it first and how to pass the text instead.
