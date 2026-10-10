# IDs and traceability

Every artifact has a stable ID. IDs are never reused or renumbered; removed items are marked `Status: withdrawn`.

## ID types

| Prefix | Artifact | Defined in (heading `## <ID> — <title>` or file name) |
|---|---|---|
| `ASM-###` | Assumption made without client confirmation | `docs/00-discovery/assumptions.md` |
| `REQ-###` | Functional requirement | `docs/01-requirements/requirements.md` |
| `NFR-###` | Non-functional requirement | `docs/01-requirements/requirements.md` |
| `UC-###` | Use case | `docs/02-use-cases/UC-###-<slug>.md` |
| `ADR-####` | Architecture decision record | `docs/03-architecture/adr/ADR-####-<slug>.md` |
| `RISK-###` | Risk or threat | `docs/03-architecture/threat-model.md` |
| `CP-###` | Checkpoint | `docs/05-implementation/checkpoints.md` |
| `MTS-###` | Manual test scenario | `docs/07-manual-testing/MTS-###-<slug>.md` |
| `CR-###` | Change request | `docs/changes/CR-###-<slug>.md` |
| `BUG-###` | Defect | GitHub issue + `docs/changes/bugs.md` |
| `Q-###` | Decision waiting for a human | `.sdlc/decisions-pending.md` |
| `FB-###` | Comment on a prototype screen | `docs/04-ux/feedback/FB-###-<slug>.md` |
| `TASK-###` | Unit of work on the task board | `backlog/tasks/` (ID from Backlog.md, see `sdlc/standards/backlog.md`) |
| `ABC-###` | Company ticket (team profile, optional) | the company tracker; accepted in branch names and PR titles when `flow.py set --ticket-pattern` names it |

Allocate IDs only with `python sdlc/tools/state.py next-id <PREFIX>` (a block: `--count 5`; task IDs come from Backlog.md). Reason: parallel subagents otherwise create duplicates. The orchestrator allocates IDs before delegating and passes them to subagents.

## Required links

Machine-read field labels stay in English in every document language: `Covers:`, `Status:`, `Acceptance:`, `Mitigation:`. Headings and prose are translated. Each artifact states what it covers in a `Covers:` line (comma-separated IDs):

```
REQ  ←  UC (Covers: REQ-…)  ←  test (tag/name contains UC-…)  ←  MTS (Covers: UC-…)
NFR  ←  ADR / test / RISK mitigation (Covers: NFR-…)
code ←  commit / PR (Refs: UC-…, REQ-…)
TASK / FB  →  Covers: UC-…, REQ-…, CR-…
```

How tests reference use cases, by stack:
- xUnit/NUnit: `[Trait("UC", "UC-012")]` or test class name containing `UC012`/`UC_012`.
- Jest/Vitest/Playwright: `describe('UC-012 password reset', …)` or `test('… @UC-012', …)`.
- pytest: `@pytest.mark.uc("UC-012")` or the ID in the test name (`test_uc_012_reset`).
- Gherkin: `@UC-012` tag on the feature or scenario.

The checker finds `UC-###`, `UC_###`, or `UC###` anywhere in files under test directories (also inside identifiers such as `TestUC012` or `PasswordReset_UC012Tests`), and lowercase `uc_###`/`uc###` when no letter precedes it.

## Checks (`sdlc/tools/trace_check.py`)

Checks are phase-aware; each phase adds rules to the previous ones.

| From phase | Rule |
|---|---|
| any | Backlog tasks and `FB` items cover only existing IDs (`REQ`, `NFR`, `UC`, `ADR`, `RISK`, `MTS`, `CR`, `FB`) |
| `requirements` | IDs are unique; every `REQ`/`NFR` has `Acceptance:` text |
| `use-cases` | every `REQ` is covered by at least one `UC`; every `UC` covers an existing `REQ` |
| `architecture` | every `ADR` has `Status:`; every `RISK` has `Mitigation:` |
| `implementation` | every implemented `UC` (a task covering it is In Review or Done, or the PR names it: `--require`) is referenced by at least one automated test; with `--final` (phase exit) and in later phases: every non-withdrawn `UC` |
| `acceptance` | every non-withdrawn `UC` is covered by at least one `MTS` |

`--write` regenerates `docs/traceability.md` (the matrix delivered to the client). Never edit that file by hand.
