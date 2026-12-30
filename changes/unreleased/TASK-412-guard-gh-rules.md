---
type: Security
ids: TASK-412
---
- Guard: gh commands are read the way gh reads them, so a refused command no longer passes with a flag before its group or action (`gh pr -R o/r merge 3 --admin`, `gh -R o/r pr review 3 --approve`, `gh pr --repo "" merge 3 --admin`, `gh -X PUT api ...`) or under an alias (`gh rs`, `gh secret remove`, `gh release new`). `gh workflow run` and a dispatch through `gh api` are refused for every workflow whose name, file, or input holds deploy, release, publish, rollback, or prod, or that is given by number (before: only release-tag and deploy-prod).
