---
name: sdlc-implementation
description: Builds the application use case by use case with parallel developer subagents - walking skeleton with run scripts, per-UC branches with tests and docs, code review, PRs to develop, and non-blocking checkpoints for human review. Use in phase `implementation`, or to implement a UC, CR, or BUG item.
---

# Implementation

Goal: every UC implemented, tested, documented, reviewed, and runnable locally. Leads: `developer` (several in parallel), `code-reviewer`. Requires G1 approved (`state.py status`).

## 1. Plan

1. Write `docs/05-implementation/plan.md`: order of UCs (dependencies first, riskiest early), grouping into checkpoints (each a user-visible slice), modules, parallel tracks that do not touch the same files.
2. Create a Backlog task per item: title `UC-007 <title>`, description `Covers: UC-007, REQ-…` plus branch `feat/UC-007-<slug>` and checkpoint `CP-003`, one acceptance criterion per Gherkin scenario, `--dep` for ordering, labels `phase:implementation,role:developer,source:agent` (`sdlc/standards/backlog.md`).
3. Set ADRs from G1 to `Status: accepted`.

## 2. Walking skeleton (always first, `CP-001`)

Repository layout from the ADR, all application parts starting and talking to each other with one trivial endpoint/screen, `docker-compose.yml` for infrastructure, `.env.example`, `run.sh` and `run.ps1` from [assets/run.sh](assets/run.sh) and [assets/run.ps1](assets/run.ps1) adapted to the stack (contract: `sdlc/standards/run-script.md`), test projects for every level, CI workflow running build, lint, tests, security scans, `trace_check.py`, and `./run.sh setup && ./run.sh test`. Developer README with quick start.

## 3. Per item (UC, CR, or BUG)

Brief a `developer` subagent with: UC file, related ADRs, module doc, prototype screen, branch name, commit format. The developer:
1. Branches from `develop`: `feat/UC-###-<slug>`.
2. Writes acceptance tests from the Gherkin scenarios (tagged with the UC ID, see `sdlc/standards/traceability.md`), then unit tests for business rules, then the code.
3. Updates `docs/05-implementation/modules/<module>.md` (business rules with BR IDs), generated reference docs, `CHANGELOG.md`.
4. Runs `./run.sh lint`, `./run.sh test`, and `./run.sh dev` smoke check.
5. Commits per `sdlc/standards/git.md`, pushes, opens a PR to `develop` with the template filled, sets the task to `In Review`.
6. After approval: checks acceptance criteria and DoD items, writes the final summary, sets the task to `Done`.

Then a **different** subagent (`code-reviewer`) reviews the PR using the checklist in `sdlc/standards/quality.md` and posts the result as a PR review. `request-changes` → back to the developer. On `approve` and green CI, squash-merge to `develop`.

Run independent items in parallel (separate branches and worktrees where the platform supports them). Rebase onto `develop` before merging.

## 4. Mark a checkpoint (non-blocking)

When a group of UCs from the plan is merged:
1. `state.py next-id CP` → `state.py checkpoint add CP-### --title "<slice>" --covers UC-…` (records a `checkpoint.ready` event).
2. Append to `docs/05-implementation/checkpoints.md`: `## CP-### — <title>`, covered UCs, tag, how to run (`./run.sh dev`, URL, demo user), verification steps, expected results.
3. Tag `cp/CP-###` on `develop` and push the tag.
4. Open a GitHub issue `CP-###: <title> ready for review` (template `checkpoint`, label `type:checkpoint`).
5. Continue immediately with the next items. Feedback is processed at the next orientation step of `sdlc-factory`.

## Done when

The DoD for `implementation` in `sdlc/process.md` is met: every UC merged with tests, CI green on `develop`, `run` works on a clean clone, all checkpoints marked. Continue with verification.
