---
name: sdlc-implementation
description: Builds the application use case by use case with parallel developer subagents - walking skeleton with run scripts, per-UC branches from main with tests and docs, code review, squash-merged PRs to main, and non-blocking checkpoints for human review. Use in phase `implementation`, or to implement a UC, CR, or BUG item.
---

# Implementation

Goal: every UC implemented, tested, documented, reviewed, merged to `main`, and runnable locally. Leads: `developer` (several in parallel, each in its own worktree), `code-reviewer`. Requires G1 approved (`state.py status`). Git rules: `sdlc/standards/git.md`.

## 1. Plan

1. On the phase branch (`feature/<phase task>-implementation`) write `docs/05-implementation/plan.md`: order of UCs (dependencies first, riskiest early), grouping into checkpoints (each a user-visible slice), modules, parallel tracks that do not touch the same files, and features that need a feature flag because they will not be finished before a release.
2. Create a Backlog task per item: title `UC-007 <title>`, description `Covers: UC-007, REQ-…` plus branch `feature/UC-007-<slug>` and checkpoint `CP-003`, one acceptance criterion per Gherkin scenario, `--dep` for ordering, labels `phase:implementation,role:developer,source:agent` (`sdlc/standards/backlog.md`).
3. Set ADRs from G1 to `Status: accepted`.

## 2. Walking skeleton (always first, `CP-001`)

Repository layout from the ADR, all application parts starting and talking to each other with one trivial endpoint/screen, `docker-compose.yml` for infrastructure, `.env.example`, `run.sh` and `run.ps1` from [assets/run.sh](assets/run.sh) and [assets/run.ps1](assets/run.ps1) adapted to the stack (contract: `sdlc/standards/run-script.md`), test projects for every level, CI workflow `ci.yml` (on PRs to `main` and `release/**`: build, lint, tests, security scans) whose job names a human adds to the required checks (`flow.py set --add-check <job>`, then `github_setup.py apply`), and `./run.sh setup && ./run.sh test`. Developer README with quick start.

## 3. Per item (UC, CR, or BUG)

Brief a `developer` subagent with: UC file, related ADRs, module doc, prototype screen, branch name (`feature/UC-###-<slug>`, `fix/BUG-###-<slug>`, `feature/CR-###-<slug>`), base `origin/main`. The developer, in its own worktree:
1. Branches from `origin/main`.
2. Writes acceptance tests from the Gherkin scenarios (tagged with the UC ID, see `sdlc/standards/traceability.md`), then unit tests for business rules, then the code.
3. Updates `docs/05-implementation/modules/<module>.md` (business rules with BR IDs), generated reference docs, `CHANGELOG.md`.
4. Runs `./run.sh lint`, `./run.sh test`, `trace_check.py --require <branch>`, and the `./run.sh dev` smoke check.
5. Commits per `sdlc/standards/git.md`, pushes, opens a PR to `main` with the template filled, and enables auto-merge (`gh pr merge <n> --squash --auto --delete-branch`).

You set the task to `In Review`. Then a **different** subagent (`code-reviewer`) reviews the PR using the checklist in `sdlc/standards/quality.md` and publishes the result (PR comment + `sdlc/review` status). `request-changes` → back to the developer, then a new review of the new head commit.

GitHub merges the PR when the required checks are green and, in the team profile, a person approved it. While a PR waits for a person, label its task `blocked` ("waiting for review by <who>") and continue with items that do not depend on it. Items that depend on unmerged code wait; never stack feature branches on each other. After the merge you set the task `Done` (acceptance criteria, DoD, final summary).

Run independent items in parallel; each developer has its own worktree, so they never share a checkout. Before you brief an item that depends on a merged one, the developer starts from the new `origin/main`.

## 4. Mark a checkpoint (non-blocking)

When a group of UCs from the plan is merged to `main`:
1. `state.py next-id CP` → `state.py checkpoint add CP-### --title "<slice>" --covers UC-…` (records a `checkpoint.ready` event).
2. Append to `docs/05-implementation/checkpoints.md`: `## CP-### — <title>`, covered UCs, tag, how to run (`./run.sh dev`, URL, demo user), verification steps, expected results.
3. Tag the merged state: `git fetch origin && git tag cp/CP-### origin/main && git push origin cp/CP-###` (checkpoint tags are not release tags).
4. Open a GitHub issue `CP-###: <title> ready for review` (template `checkpoint`, label `type:checkpoint`).
5. In a long phase, open the phase PR at a checkpoint as well, so the board and plan reach `main`; continue on a fresh phase branch afterwards.
6. Continue immediately with the next items. Feedback is processed at the next orientation step of `sdlc-factory`.

## Done when

The DoD for `implementation` in `sdlc/process.md` is met: every UC merged to `main` with tests, CI green on `main`, `python sdlc/tools/trace_check.py --final` passes, `run` works on a clean clone, all checkpoints marked. Open the phase PR and continue with verification.
