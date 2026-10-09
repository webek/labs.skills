# Git standard

Identical in every project. Enforced by `sdlc/hooks/` (local) and `.github/workflows/sdlc-checks.yml` (CI).

## Branches

| Branch | Purpose | Who merges into it |
|---|---|---|
| `main` | Released, client-approved code. Protected. | Humans only (after G2/G3) |
| `develop` | Integration branch. Always green, always runnable. | Agents, after CI is green and a reviewer subagent approved |
| work branches | One item each, short-lived (hours, not days) | — |

Work branch names:

```
<type>/<ID>-<short-slug>        feat/UC-012-password-reset
phase/<nn>-<phase>              phase/04-architecture
release/v<semver>               release/v1.2.0
hotfix/BUG-<###>-<slug>         hotfix/BUG-031-login-timeout
```

- `type`: `feat`, `fix`, `refactor`, `perf`, `test`, `docs`, `build`, `ci`, `chore`, `spike`.
- `ID` is required for `feat`, `fix`, `refactor`, `perf`, `test`; optional for the rest. Any ID from `sdlc/standards/traceability.md` is valid, including `FB-###` and `TASK-###`.
- Slug: lowercase, digits, hyphens, at most 5 words.

## Commits — Conventional Commits 1.0

```
<type>(<scope>): <subject> [<ID>]

<body: what and why, wrapped at 100 chars>

Refs: UC-012, REQ-004
Checkpoint: CP-007
BREAKING CHANGE: <description>          (only when applicable; also add ! after scope)
```

- Subject: imperative, lowercase start, no trailing period, header at most 72 characters.
- `scope`: module or bounded context name from the architecture (e.g. `auth`, `billing`, `infra`, `docs`).
- `feat`, `fix`, `refactor`, `perf`, `test` must reference at least one ID (in `[ ]` or `Refs:`).
- One logical change per commit; code, tests, and docs for that change go in the same commit.
- Agents add the trailer `Co-authored-by:` only if the platform does so by default; never invent authors.

Examples:

```
feat(auth): add password reset via email link [UC-012]
fix(billing): round VAT per line item instead of per invoice [BUG-007]
docs(adr): record choice of PostgreSQL [ADR-0003]
```

## Pull requests

- Title: same format as a commit header (it becomes the squash-merge commit).
- Body: `.github/pull_request_template.md`, every section filled; write "n/a" with a reason instead of deleting a section.
- Size: aim for under 400 changed lines excluding generated files; split larger work.
- Merge method: squash into `develop`; merge commit (no squash) from `develop` into `main` so release history keeps item commits.
- Required before merge to `develop`: CI green, reviewer subagent approval recorded as a PR review/comment, docs and traceability updated.
- Agents never merge into `main`.

## Versions and releases

- Semantic Versioning: `MAJOR.MINOR.PATCH`; `0.x` until G3, `1.0.0` at first production release.
- `CHANGELOG.md` in Keep a Changelog format, updated in each PR under `## [Unreleased]`.
- Tags: `v1.2.0` for releases, `cp/CP-007` for checkpoints.

## Issues (GitHub)

Use `.github/ISSUE_TEMPLATE/`. Labels: `type:feature|bug|change-request|checkpoint|decision`, `phase:<name>`, `priority:p0..p3`. The issue title starts with the ID: `CP-007: Password reset flow ready for review`.
