---
name: sdlc-use-cases
description: Writes use cases (UC) with flows, business rules, and Gherkin acceptance criteria covering every functional requirement. Use in phase `use-cases`, or when a requirement needs a new or updated use case.
---

# Use cases

Goal: every requirement described as concrete user–system interaction with all logic written down, so it can be built, tested, and verified by the client without reading code. Lead subagent: `business-analyst`. Outputs in `docs/02-use-cases/`.

## Steps

1. Read `requirements.md`, `glossary.md`, `data-inventory.md`, brief roles.
2. **Plan the set** in `docs/02-use-cases/index.md`: table of UC ID, title, primary actor, covered REQs, priority. Group by role or module. Aim for one user goal per UC (Cockburn "sea level"); split UCs with more than ~9 main-flow steps.
3. Allocate IDs (`state.py next-id UC`) and write each UC in parallel subagents, one file `UC-###-<slug>.md` from [assets/use-case.md](assets/use-case.md).
4. Each UC must contain:
   - `Covers:` the REQ/NFR IDs, `Status:` draft | accepted | withdrawn
   - primary actor, stakeholders, trigger, preconditions, postconditions (success and failure)
   - main flow (numbered), alternative flows (`3a.`), error flows
   - **business rules** numbered `BR-<UC>-<n>` (validations, calculations, state transitions, permissions) with exact values
   - data read/written (link to data-inventory categories)
   - UI notes (screens, for the UX phase) or API notes for non-UI actors
   - Gherkin acceptance criteria: one scenario per main flow, per alternative, per error, per business rule boundary; tag the feature `@UC-###`
5. **Review**: `qa-engineer` checks every scenario is testable and every BR has a boundary scenario; a second `business-analyst` checks REQ coverage and consistency with the glossary.
6. `python sdlc/tools/trace_check.py --write` — must report every REQ covered.

## Done when

The DoD for `use-cases` in `sdlc/process.md` is met. Continue with `sdlc-architecture`.
