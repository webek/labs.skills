# Factory process

One process for every project. Phases run in order; within a phase, independent work runs in parallel subagents. Phase names and IDs below are used in `.sdlc/state.json`, Backlog labels (`phase:<name>`), and reports. Git and GitHub rules, including the `team` and `solo` collaboration profiles: [standards/git.md](standards/git.md).

## Phases

| # | Phase (`state.phase`) | Skill | Lead subagent | Main outputs | Ends with |
|---|---|---|---|---|---|
| 00 | `intake` | `sdlc-factory` | orchestrator (main session) | `.sdlc/state.json`, `.sdlc/flow.json`, materials in `context/` | — |
| 01 | `discovery` | `sdlc-discovery` | business-analyst | project brief, interview log, constraints, budget | interview answered |
| 02 | `requirements` | `sdlc-requirements` | business-analyst | SRS: `REQ-###`, `NFR-###`, glossary, data inventory | — |
| 03 | `use-cases` | `sdlc-use-cases` | business-analyst | `UC-###` + Gherkin acceptance criteria | — |
| 04 | `architecture` | `sdlc-architecture` | solution-architect | arc42, C4, `ADR-####`, tech selection, infra design, threat model, cost estimate | — |
| 05 | `ux` | `sdlc-ux-mockups` | ux-designer | clickable prototype for every UI use case | **G1** design acceptance |
| 06 | `implementation` | `sdlc-implementation` | task-planner (specs) + backend-/mobile-developer (one fresh session per spec) + quick-/code-reviewer | `tasks/*.yaml` specs, code, tests, run scripts, `CP-###` checkpoints | — |
| 07 | `verification` | `sdlc-testing`, `sdlc-security-compliance` | qa-engineer, security-auditor | test report, security and compliance report | — |
| 08 | `documentation` | `sdlc-documentation` | technical-writer | user guide, technical docs, handover | — |
| 09 | `acceptance` | `sdlc-manual-testing` | qa-engineer | `release/1.0` cut, `MTS-###` manual scenarios, UAT log | **G2** UAT acceptance |
| 10 | `deployment` | `sdlc-deployment` | devops-engineer | deployment plan, CI/CD, runbook, release `v1.0.0` | **G3** go-live approval |

Cross-cutting skills, usable in any phase: `sdlc-gate-review` (prepares and records a gate), `sdlc-change-request` (any change after G1), `sdlc-maintenance` (fixes and patch releases after go-live), `sdlc-retrospective` (lessons for the factory template at project end or on demand).

## Context inbox

Humans add material to `context/` (`client/`, `team/`, `reference/`) at any time. On every start and resume the orchestrator runs `sdlc/tools/context.py scan`, processes new and changed files (before G1 into the documents, after G1 through `CR-###`), acknowledges them, and regenerates `docs/00-discovery/sources.md`. Details: `sdlc-factory` skill → "Context inbox".

## Task board and activity log

Work items live in Backlog.md (`backlog/`), set up by `state.py init`. Agents report activity to `.sdlc/events/` with `sdlc/tools/events.py`; the dashboard (`python sdlc/tools/dashboard.py up`) shows both. Rules: `sdlc/standards/backlog.md`.

## Gates (the only planned stops)

| Gate | After phase | Human decides | Package prepared by `sdlc-gate-review` |
|---|---|---|---|
| G1 | 05 `ux` | Scope, use cases, architecture, technology, budget, mockups | `docs/gates/G1-report.md` |
| G2 | 09 `acceptance` | Application works as specified; manual tests passed on the release candidate | `docs/gates/G2-report.md` |
| G3 | 10 `deployment` (plan ready) | Production deployment may proceed | `docs/gates/G3-report.md` |

Gate outcomes: `approved`, `approved-with-changes` (create `CR-###` items, implement, continue without a new gate unless a CR is a one-way door), `rejected` (return to the named phase). Only a human records a decision: in the dashboard, with a chat message such as `G1 approved` (a hook records it), or in a decision file in `context/team/`. Agents set a gate only to `pending` when the package is ready.

**The next release.** Approved changes (`CR-###`) after a release go into the next one. It starts with `state.py set-phase implementation`, or `acceptance` when everything for it is merged. When a released project goes back like this, the tool opens G2 and G3 again (status `reopened`), because both decisions were about the released version; they stay in `.sdlc/state.json` under `earlier`. The reports of that version do not count: write new ones, then set the gate to `pending`. G1 and the finished phases before `acceptance` stay as they are; check their Definition of Done on the way. Finish a release with `complete-phase deployment` first: before that, a project that goes back keeps its approved gates. A project that went back before this rule existed gets the same with its next `set-phase` or `complete-phase` that enters a phase, also the current one, whatever was decided meanwhile; when the gates opened on entering `deployment`, go back with `state.py set-phase acceptance` for the new G2 report. Not while it is already back in `deployment`: it looks like a released one, so its gates open only when it leaves; run `state.py set-phase acceptance` when its version has no decisions of its own. When a person rejects G3 after a release and the rework stays in `deployment`, G2 stays approved. A patch release (`sdlc-maintenance`) stays in `deployment` and needs no gate.

The discovery interview is not a gate but needs the client's answers. Ask all questions in one batch, grouped and prioritized; continue with documented assumptions (`ASM-###`) for anything not answered.

## Phase protocol (every phase)

1. **Enter**: `complete-phase` of the previous phase has entered this one; after a gate decision run `python sdlc/tools/state.py set-phase <phase>`. Create the phase task (`Phase <nn> <phase>`, label `phase:<phase>`, type `docs`) and, for documentation phases, branch `feature/<phase task ID>-<phase>` from the current `origin/main`. Implementation uses one branch per item instead.
2. **Plan**: create one Backlog.md task per deliverable (label `phase:<phase>`, phase milestone, `Covers:` IDs, acceptance criteria), following `sdlc/standards/backlog.md`.
3. **Execute**: delegate independent items to subagents in parallel; each returns paths of files it changed and IDs it touched.
4. **Review**: a different subagent reviews each deliverable against the phase DoD.
5. **Verify**: `python sdlc/tools/trace_check.py --write` passes for the phase (`--final` at the end of implementation).
6. **Exit**: tick the DoD, then `state.py complete-phase <phase>`: it refuses while tasks of the phase are not finished, and it enters the next phase, or names the gate when the phase ends with one that is not approved. Open the phase PR to `main` and enable auto-merge (`gh pr merge --squash --auto`). The next phase starts from `main` after that PR is merged. When it waits for a human review (team profile), start the next phase on a branch stacked on the phase branch and, after the squash merge, move it with `git rebase --onto origin/main <old phase branch>`.

## Definition of Done per phase

- **intake**: state, profile, and board exist; `python sdlc/tools/ci_preflight.py check` says READY: a test run of this repository was green on the runner that CI uses, or a runner works on such jobs right now.
- **discovery**: brief covers problem, goals, users, scope in/out, constraints, budget, deadline, platforms, integrations, compliance scope, data migration from existing systems, docs language; open questions answered or turned into `ASM-###`; `context.py scan --strict` passes.
- **requirements**: every goal maps to at least one `REQ`; NFRs cover the ISO 25010 categories that apply; every `REQ` is testable (has a measurable criterion); personal data inventory filled.
- **use-cases**: every `REQ` is covered by at least one `UC`; every `UC` has actor, preconditions, main flow, alternatives, errors, and Gherkin criteria.
- **architecture**: every significant choice has an ADR; tech selection scored against budget and team skills; C4 context and container diagrams; threat model (STRIDE) with mitigations mapped to `NFR`/`ADR`; target OWASP ASVS level set; data migration approach if the brief lists existing data; infra and monthly cost estimate.
- **ux**: every UC with a UI has a reachable screen in the clickable prototype; navigation between screens works; states (empty, loading, error) shown; mobile apps: every platform from the brief shown with its conventions, device-state screens (permissions, push, offline) present, and the simulated device behaviour listed in `ux-spec.md`.
- **implementation**: every UC implemented, tested, documented, merged to `main`, and marked by a checkpoint; CI green on `main`; `trace_check.py --final` passes; `run` script works on a clean clone.
- **verification**: all UC acceptance tests and integration tests pass; no open critical/high findings from SAST, SCA, secret scan, DAST; ASVS checklist and GDPR checklist completed.
- **documentation**: user guide covers every UC; technical docs match code; `trace_check.py --phase documentation` passes.
- **acceptance**: `release/1.0` cut by a human; every UC has at least one `MTS`; UAT results recorded against a named release candidate; defects fixed (scenario 4: fix on `main` + backport) or accepted by the client.
- **deployment**: environments, pipeline (build once, TEST, tag, PROD), secrets handling, monitoring, backup, rollback, and runbook documented and tested on staging/TEST; GitHub configuration matches the profile (`github_setup.py check`).

## Checkpoints (non-blocking review points)

A checkpoint marks a slice a human can run and check, without stopping work. Use `sdlc-implementation` → "Mark a checkpoint". Each `CP-###` has: covered UC IDs, git tag `cp/CP-###` on `main`, run command, verification steps, expected result. Feedback arrives later as GitHub issue comments or a chat message (`CP-004 accepted`); rejected checkpoints become `BUG-###` or `CR-###` items in the task list.

## Continuation rules (for the orchestrator)

- One session finishes one work item, then `python sdlc/tools/handoff.py next "<next step>"` and the end of the turn. Interactive: the person runs `/clear` and types "continue". Autopilot and the runner start the next item in a fresh session.
- Any other text-only end of turn is a report. If the current phase has open Backlog tasks without the `blocked` label, continue with them. The `Stop` hook enforces this in Claude Code, OpenAI Codex, and GitHub Copilot; tasks that wait for a person carry `blocked` (or `needs-decision` with a `Q-###`).
- Every start and resume, and autopilot before every round, asks `ci_preflight.py check`; a green test run counts for 24 hours. When GitHub refuses hosted jobs for billing and a private repository has its own runner online that no runner of the organization competes with, the agent moves CI there with `ci_preflight.py switch`; in every other case a person gets the exact commands, and only work that needs no merge goes on; autopilot stops when a person has to act ([self-hosted-runner.md](standards/self-hosted-runner.md), "Preflight").
- If background work (subagent, long command) is still running, wait for its result before marking anything done.
- After three automatic continuations on the same item without progress, record a blocker in `.sdlc/state.json`, label the task `blocked`, and move to the next independent item.
- `state.py project --mode supervised` turns off the forced continuation for a project where a person wants to steer each step.
