# Quality and testing standard

## Test levels

| Level | What | When written | Gate |
|---|---|---|---|
| Unit | Business rules, calculations, validation | With the code | PR |
| Integration | Module + real dependencies (DB, queue) via Testcontainers or docker compose | With the code | PR |
| Acceptance (UC) | Each Gherkin scenario of a UC, through the public interface (API or UI) | With the UC implementation | PR |
| End-to-end | Main user journeys across UCs in a browser/device (Playwright, Maestro, Appium, WinAppDriver) | Implementation, completed in verification | `main` nightly + verification + each release candidate |
| Contract | External API integrations | With the integration | PR |
| Performance | NFR targets (latency, throughput) | Verification | verification |
| Security | SAST, SCA, secrets (PR); DAST, auth tests (verification) | See security-compliance.md | PR + verification |
| Accessibility | WCAG 2.2 AA automated checks (axe) for UI | With UI code | PR |
| Manual | `MTS-###` scenarios run by human testers | Acceptance phase | G2 |

## Rules

1. **A UC is done only when** all of its Gherkin scenarios have passing automated tests tagged with the UC ID.
2. **Tests first for business rules.** Write the failing test from the acceptance criterion, then the code.
3. **No mocks of what you own** at integration level: use real DB/queue in containers. Mock only third-party services, with contract tests.
4. **Deterministic tests.** No sleeps, no order dependence, fixed clocks and seeds. A flaky test is a bug (`BUG-###`).
5. **Test data** comes from `./run.sh seed` fixtures; never real personal data.
6. **Coverage** is a signal, not a goal: at least 80% line coverage for domain/business modules; every branch of a business rule tested.
7. **Never weaken a test to make it pass.** If the requirement changed, change it through a `CR-###`.

## CI quality bar (every PR to `main` and `release/*`)

- Build, lint, format check, type check.
- Unit, integration, acceptance tests green.
- SAST, dependency scan (no new high/critical), secret scan clean.
- `python sdlc/tools/trace_check.py --require "<branch> <title>"` passes for the current phase (during implementation it checks the UCs that are implemented or named in the PR; `--final` at the phase exit checks all).
- Commit, branch, and PR title lint (`git_lint.py`); a PR to `release/*` names its counterpart on `main`.
- `./run.sh test` works from a clean checkout (the CI job runs it).
- CI jobs that start containers are isolated per run: own `COMPOSE_PROJECT_NAME`, `down -v` in an `if: always()` step, free host ports (`sdlc/standards/run-script.md` → "CI isolation").

## Code review (reviewer subagent checklist)

Two levels: `quick-reviewer` (diff against the task spec, every PR with `review: quick`) and `code-reviewer` (deep; `review: deep` specs, auth, permissions, crypto, personal data, data migrations, concurrency, or an escalation). Reviewers rely on CI for the test run and read the diff once.


Correctness against the UC and its business rules · tests cover every acceptance scenario · security (input validation, authz on every endpoint, no secrets, safe queries) · personal data handling matches data-inventory · errors handled and logged without personal data · docs updated · naming and structure match the architecture · no dead code or TODO without an ID.

Review result is one of: `approve`, `request-changes` (list of concrete findings with file:line), `blocked` (needs a decision → `Q-###`). Minor findings alone give `approve`: they stay in the PR comment and do not use up a round. A review lists at most five minor findings, the most useful first, and says how many more it left out, because each one costs the author work. The orchestrator lists the minor findings of an approved PR as follow-ups in the task's final summary and makes a task of any that needs a change.

Publishing the result (the author and the reviewer subagent use the same GitHub account, and GitHub does not let an account approve its own PR):
1. Comment on the PR: `gh pr comment <n> --body-file <review.md>` with the result and the findings.
2. Commit status on the PR head: `gh api repos/{owner}/{repo}/statuses/<head-sha> -f state=<success|failure> -f context=sdlc/review -f description="<approve|request-changes|blocked>: <one line>"`.

`sdlc/review` is a required check in the `solo` profile; in the `team` profile a person approves the PR as well (`sdlc/standards/git.md`).

### Review rounds

A task gets at most two review rounds, counted across PRs that replace each other. A round is a `request-changes` that a reviewer subagent published on a new head commit. Neither a second opinion on a disputed finding nor a narrow check of an applied fix that ends in `approve` is a new round. The orchestrator counts the rounds from the review comments on the PRs.

After the second round no further rework session runs on the task until the planner or a person has decided, because a problem that two rounds did not solve is rarely in the code alone:
- **No finding is in dispute** (the spec is the cause, or the rework failed twice): the item goes back to `task-planner` with the findings of both rounds. The planner corrects or splits the spec, and the count starts again, once. When the corrected spec also reaches two rounds, the item goes to a person.
- **A finding is still in dispute, or the item goes to a person**: record a `Q-###` in `.sdlc/decisions-pending.md` with the findings and both positions, label the task `needs-decision`, and continue with independent work.

Disputed findings, in any round: an author who considers a finding wrong leaves that code as it is and gives the proof in the PR (`file:line`, or a command and its result). The orchestrator then asks one second reviewer, once per finding: `code-reviewer` in a new session, never the session that raised the finding.
- It finds the finding wrong: the finding is dropped, and the second reviewer publishes the result for this head from the findings that remain open.
- It upholds the finding: the author fixes it. If the author still disputes it, record the `Q-###` at once; do not ask a third reviewer.

A disputed finding blocks the merge like any other. Only a fix, the second reviewer, or a person removes it.

## Definition of Done for an implementation item

Code + tests + docs in one PR · CI green · reviewer approval · trace check passes · `./run.sh dev` still works · checkpoint marked if the item completes a user-visible slice · changelog fragment added.
