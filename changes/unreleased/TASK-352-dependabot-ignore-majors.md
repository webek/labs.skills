---
type: Changed
ids: TASK-352
---
- Dependabot no longer opens major version updates: every entry in `.github/dependabot.yml` ignores `semver-major`, and `sdlc/standards/security-compliance.md` requires the same of every entry a project adds; a major upgrade goes through an ADR and a task spec.
