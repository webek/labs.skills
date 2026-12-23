---
name: sdlc-implementation
description: Builds the application use case by use case - walking skeleton with run scripts, task-planner splitting each UC into small YAML task specs, one fresh session per spec (runner.py or delegation), quick or deep review, squash-merged PRs to main, and non-blocking checkpoints for human review. Use in phase `implementation`, or to implement a UC, CR, or BUG item.
---

# Implementation

Goal: every UC implemented, tested, documented, reviewed, merged to `main`, and runnable locally. Leads: `task-planner` (specs), `backend-developer` / `mobile-developer` / `developer` (one spec each, own worktree, fresh session), `quick-reviewer` and `code-reviewer`. Requires G1 approved (`state.py status`). Git rules: `sdlc/standards/git.md`.

## 1. Plan

1. On the phase branch (`feature/<phase task>-implementation`) write `docs/05-implementation/plan.md`: order of UCs (dependencies first, riskiest early), grouping into checkpoints (each a user-visible slice), modules, parallel tracks that do not touch the same files, and features that need a feature flag because they will not be finished before a release.
2. Create one parent Backlog task per UC/CR/BUG: title `UC-007 <title>`, description `Covers: UC-007, REQ-…` and checkpoint `CP-003`, one acceptance criterion per Gherkin scenario, `--dep` for ordering, labels `phase:implementation,role:task-planner,source:agent` (`sdlc/standards/backlog.md`).
3. Set ADRs from G1 to `Status: accepted`.
4. Split each parent with `task-planner` (one UC per brief) into task specs `tasks/<ID>.yaml` (`sdlc/standards/task-spec.md`): small slices (≤ ~200 changed lines, ≤ 6 files) that pass the Plan quality bar, each with its own Backlog subtask (`-p <parent>`, label `spec`), tier, role, and acceptance commands. `python sdlc/tools/spec.py validate --strict` must pass before anything is executed. A spec that fails validation goes back to `task-planner`, never to a developer.
## 2. Walking skeleton (always first, `CP-001`)

Repository layout from the ADR, all application parts starting and talking to each other with one trivial endpoint/screen, `docker-compose.yml` for infrastructure, `.env.example`, `run.sh` and `run.ps1` from [assets/run.sh](assets/run.sh) and [assets/run.ps1](assets/run.ps1) adapted to the stack (contract: `sdlc/standards/run-script.md`), test projects for every level, CI workflow `ci.yml` (on PRs to `main` and `release/**`: build, lint, tests, security scans; compose state and host ports isolated per run with a `down -v` teardown in an `if: always()` step, `run-script.md` → "CI isolation") whose job names a human adds to the required checks (`flow.py set --add-check <job>`, then `github_setup.py apply`), and `./run.sh setup && ./run.sh test`. Developer README with quick start.

## 3. Per spec (fresh session per task)

Specs are executed in **fresh sessions**, one per spec, so no session carries the history of another task:

- **Runner (preferred, started by a person):** `python sdlc/tools/runner.py run --parallel 2`. It picks ready specs (`spec.py ready`), starts a new headless session of the preferred harness (`presence.py use <harness>`) with the model of the spec's tier and the compact brief from `spec.py brief <ID>`, and records each run (tokens, cost, log) for the dashboard's Live view. The runner sets the task `In Progress` before a session starts (back to `To Do` after a usage limit) and does not start a task again once a run finished; the session itself never touches the board. Check progress with `runner.py status`; never start `runner.py run` yourself.
- **Without the runner:** set the task `In Progress` and delegate the spec to its `role` with the output of `python sdlc/tools/spec.py brief <ID>` as the whole brief (no extra context), at the spec's tier.

The agent of the spec, in its own worktree: branches from `origin/<base>`, writes the tests, then the code, runs the `acceptance` commands, commits per `sdlc/standards/git.md`, opens the PR with the template and a changelog fragment, enables auto-merge only when `github_setup.py check` passes, and finishes without waiting for CI. It ends with a JSON status line (`done`, `blocked`, `failed`).

The agent never runs the backlog CLI. You move the subtask to `In Review` after reading its run record (`runner.py status`, the agent's status line) or its PR, and to `Done` after the merge. Review by a **different** subagent: `quick-reviewer` for `review: quick`, `code-reviewer` for `review: deep` or when quick-reviewer returns `escalate`. Reviewers read the diff once and rely on CI for the test run. `request-changes` → write the findings to a file and start a new fresh session for the same spec with them appended to the brief: ask the person to run `runner.py run --retry --tasks <ID> --notes-file <findings>` (`--retry` because the task already has a finished run), or delegate again with `spec.py brief <ID> --notes-file <findings>` as the whole brief; then a new review of the new head commit. A spec that fails twice goes back to `task-planner` to be split or corrected; for disputed findings and after two `request-changes` rounds on a task follow `sdlc/standards/quality.md` → "Review rounds".

GitHub merges the PR when the required checks are green and, in the team profile, a person approved it. While a PR waits for a person, label its subtask `blocked` ("waiting for review by <who>") and continue with specs that do not depend on it. Never stack feature branches on each other. After the merge you set the subtask `Done`; the parent is `Done` when all its subtasks are.

Do not watch CI from a session (`sleep`, `until`, `--watch`). Check PR states once at the next orientation (`gh pr list … --json`), and when CI is stopped for reasons outside the repository (billing, outage), record one blocker and stop starting new specs that need a merge.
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
