---
name: sdlc-change-request
description: Handles any change to accepted scope after G1 - impact analysis across requirements, use cases, architecture, code, tests, docs, and cost; CR document; propagation through all affected artifacts. Use when the client asks for a change, a gate is approved with changes, checkpoint, UAT, or mockup feedback (FB-###) asks for different behavior, a human task changes scope, or a requirement turns out wrong.
---

# Change request

Every change after G1 goes through a `CR-###`, so documentation, code, and tests stay consistent and the client sees the cost of each change. Lead subagent: `business-analyst`; `solution-architect` for impact.

## Steps

1. `python sdlc/tools/state.py next-id CR`; write `docs/changes/CR-###-<slug>.md` from [assets/change-request.md](assets/change-request.md) with the request verbatim and its source (gate, CP issue, UAT, `FB-###`, Backlog task, email, or a `context/` file).
2. **Impact analysis**: use `docs/traceability.md` to find affected REQ, UC, ADR, RISK, modules, tests, MTS, user guide chapters, and checkpoints. Estimate effort and change in running cost.
3. **Classify**:
   - Two-way door (fits accepted architecture and budget, does not remove an accepted UC) → `Status: accepted` by the orchestrator, continue.
   - One-way door (new cost, removes/materially changes an accepted UC, changes technology) → `Q-###` with the impact summary; block only this CR.
4. **Propagate in this order** on branch `feature/CR-###-spec-<slug>` from `origin/main` (PR title `docs(<scope>): … [CR-###]`): requirements (new IDs or edits; withdrawn items keep their ID with `Status: withdrawn`) → UCs (flows, BRs, Gherkin) → ADR (new ADR superseding the old one, never edit an accepted ADR) → threat model and data inventory if affected → prototype if UI changes. Every edited document gets a change note: `Changed by CR-###`.
5. **Implement** through `sdlc-implementation` as a Backlog task `CR-### <title>` (type `change-request`, `Covers: CR-###, <affected IDs>`) on branch `feature/CR-###-<slug>` (or `fix/CR-###-<slug>`) from `origin/main`, after the spec PR is merged, updating tests, module docs, user guide, MTS, and a changelog fragment (`changes/unreleased/`) in the same PR. Never weaken an existing test without this CR.
6. A CR for a version that is already released goes to the next release from `main`; only a defect fix is copied to `release/X.Y` (label `backport release/X.Y`, `sdlc-maintenance`).
7. `python sdlc/tools/trace_check.py --write`; set `Status: done` in the CR with the PR link. If the source was an `FB-###`, write the CR into its **Resolution** and set it `fixed`.
