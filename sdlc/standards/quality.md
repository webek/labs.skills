# Quality and testing standard

## Test levels

| Level | What | When written | Gate |
|---|---|---|---|
| Unit | Business rules, calculations, validation | With the code | PR |
| Integration | Module + real dependencies (DB, queue) via Testcontainers or docker compose | With the code | PR |
| Acceptance (UC) | Each Gherkin scenario of a UC, through the public interface (API or UI) | With the UC implementation | PR |
| End-to-end | Main user journeys across UCs in a browser/device (Playwright, Maestro, Appium, WinAppDriver) | Implementation, completed in verification | `develop` nightly + verification |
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

## CI quality bar (every PR to `develop`)

- Build, lint, format check, type check.
- Unit, integration, acceptance tests green.
- SAST, dependency scan (no new high/critical), secret scan clean.
- `python sdlc/tools/trace_check.py` passes for the current phase.
- Commit and PR title lint (`git_lint.py`).
- `./run.sh test` works from a clean checkout (the CI job runs it).

## Code review (reviewer subagent checklist)

Correctness against the UC and its business rules · tests cover every acceptance scenario · security (input validation, authz on every endpoint, no secrets, safe queries) · personal data handling matches data-inventory · errors handled and logged without personal data · docs updated · naming and structure match the architecture · no dead code or TODO without an ID.

Review result is one of: `approve`, `request-changes` (list of concrete findings with file:line), `blocked` (needs a decision → `Q-###`).

## Definition of Done for an implementation item

Code + tests + docs in one PR · CI green · reviewer approval · trace check passes · `./run.sh dev` still works · checkpoint marked if the item completes a user-visible slice · CHANGELOG updated.
