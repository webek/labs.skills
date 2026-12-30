---
type: Security
ids: TASK-414
---
- Guard: the GitHub token stays inside gh and git. Refused: commands that print it (`gh auth token`, `gh auth git-credential`, `gh auth status --show-token` or `-t`, `git credential fill`, `git credential-<helper> get`, `git-credential-<helper> get`, also with a flag before the action), and raw HTTP that writes to `api.github.com` or `uploads.github.com` with `curl`, `wget`, `Invoke-RestMethod`, or `Invoke-WebRequest` (a method other than GET, HEAD, or OPTIONS, or a request body), because such a request passes every gh rule of the guard. Reads of the API, `gh auth status`, and requests to other hosts stay allowed.
