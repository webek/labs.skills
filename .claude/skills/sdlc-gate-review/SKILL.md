---
name: sdlc-gate-review
description: Prepares a gate package (G1 design, G2 UAT, G3 go-live) for human decision, presents it, and records the decision in project state. Use at the end of phases ux, acceptance, and deployment, or when the user replies with a gate decision.
---

# Gate review

Gates are the only planned stops for approval. The human must be able to decide from the report alone, in about 15 minutes, with links for depth.

## Prepare

1. Run `python sdlc/tools/trace_check.py --write` and `python sdlc/tools/state.py validate`; both must pass (fix first).
2. Write `docs/gates/<G>-report.md` from [assets/gate-report.md](assets/gate-report.md), in the docs language. Content per gate:
   - **G1**: scope summary (UC list by priority), key requirements and NFR targets, architecture overview (C4 container diagram), technology choices with reasons (ADRs), threat model summary and ASVS level, cost estimate (development and monthly running), plan and checkpoints, prototype link (`docs/04-ux/prototype/index.html`), open assumptions (`ASM-###`) and questions (`Q-###`).
   - **G2**: UAT results (pass/fail per MTS), defects fixed and open, test report and security report summaries, medium findings needing acceptance, CRs implemented, documentation status, release candidate tag.
   - **G3**: deployment plan summary, staging proof (deploy, rollback, restore results), runbook and monitoring readiness, production cost, go-live checklist, rollback criteria, who triggers the release.
3. Commit the report on the phase branch, open the phase PR to `develop`, and set the gate pending: `state.py gate <G> pending --by orchestrator`. Then `python sdlc/tools/events.py emit --type gate.ready --role orchestrator --ids <G> --note docs/gates/<G>-report.md` so the dashboard lists it under decisions.

## Present (planned stop)

End the turn with a short message: what is ready, where the report is, the decisions needed, and the exact reply format:

```
<G> approved
<G> approved-with-changes: <list>
<G> rejected: <reason and phase to return to>
```

Also include every open `Q-###` so the human answers everything at once.

## Record the decision

1. `python sdlc/tools/state.py gate <G> <approved|approved-with-changes|rejected> --by "<name>" --notes "<summary>"`. A decision made in the dashboard is already recorded this way (with a file in `context/team/`); only confirm it.
2. Append the decision (date, person, verbatim text) to the report's "Decision" section.
3. Outcome:
   - `approved` → G1: set ADRs and UCs to `accepted`, start `implementation`. G2: start `deployment`. G3: proceed with release steps in `sdlc-deployment`.
   - `approved-with-changes` → one `CR-###` per change via `sdlc-change-request`; continue to the next phase while CRs are implemented, unless a CR is a one-way door.
   - `rejected` → `state.py set-phase <named phase>`, create Backlog tasks from the reasons (label `phase:<named phase>`), rework, and prepare the gate again.
