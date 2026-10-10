---
name: sdlc-testing
description: Verifies the integrated application - completes end-to-end, performance, and accessibility tests, closes coverage gaps against use cases and NFRs, and writes the test plan and test report. Use in phase `verification`, or when test coverage of use cases or NFRs must be checked.
---

# Testing (verification)

Goal: evidence that every UC and NFR works on the integrated `main` build. Lead subagent: `qa-engineer`. Runs in parallel with `sdlc-security-compliance`. Outputs in `docs/06-quality/`. Standard: `sdlc/standards/quality.md`.

## Steps

1. Phase branch `feature/<phase task>-verification` from `origin/main`. Run `./run.sh setup` and `./run.sh test` on a clean clone of `main`; failures become `BUG-###` items first.
2. **Test plan** `test-plan.md`: scope, levels and tools, environments, test data, entry/exit criteria, a coverage table UC → automated tests (from `docs/traceability.md`) and NFR → test or measurement.
3. **Close gaps**: every Gherkin scenario has a passing tagged test; every business rule boundary is tested; add missing tests through `developer` subagents on `feature/UC-###-<slug>-tests` branches (PR title `test(<scope>): … [UC-###]`).
4. **End-to-end**: main user journeys per role across UCs (Playwright for web, Maestro/Appium for mobile, WinAppDriver/Playwright for desktop), run against `./run.sh dev`.
5. **NFR tests**: performance (k6 or the ADR tool) against NFR targets, with numbers; accessibility (axe, WCAG 2.2 AA) on every screen; compatibility on the browsers/devices from the brief; backup/restore if an NFR requires it.
6. **Defects**: each failure → `BUG-###` (GitHub issue with template `bug`, line in `docs/changes/bugs.md`), fixed through `sdlc-implementation` on `fix/BUG-###-<slug>` from `origin/main`, with a regression test.
7. **Test report** `test-report.md`: build/commit tested, results per level (passed/failed/skipped), coverage per module, NFR measurements vs targets, open defects by severity, flaky tests, conclusion.
8. **Review**: `code-reviewer` reviews new tests for determinism and real assertions.

## Done when

All UC acceptance and integration tests pass, NFR targets are met or have a `Q-###`/`CR-###`, and the verification part of the DoD in `sdlc/process.md` is met together with the security report.
