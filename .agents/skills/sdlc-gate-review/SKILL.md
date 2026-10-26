---
name: sdlc-gate-review
description: Prepares a gate package (G1 design, G2 UAT, G3 go-live) for human decision, presents it, and applies the decision a human recorded in project state. Use at the end of phases ux, acceptance, and deployment, or when the user replies with a gate decision.
---

# Gate review

Gates are the only planned stops for approval. The human must be able to decide from the report alone, in about 15 minutes, with links for depth. Only a human records the decision; you prepare, present, and then act on it.

## Prepare

1. Run `python sdlc/tools/trace_check.py --write` (G2 and G3: add `--final`) and `python sdlc/tools/state.py validate`; both must pass (fix first).
2. Write `docs/gates/<G>-report.md` from [assets/gate-report.md](assets/gate-report.md), in the docs language. Content per gate:
   - **G1**: scope summary (UC list by priority), key requirements and NFR targets, architecture overview (C4 container diagram), technology choices with reasons (ADRs), threat model summary and ASVS level, cost estimate (development and monthly running), plan and checkpoints, prototype link (`docs/04-ux/prototype/index.html`; mobile apps: the platforms shown, how to open it on a phone, and the device behaviour table from `ux-spec.md` that lists what the prototype only simulates), collaboration profile and GitHub configuration status (`github_setup.py check`), open assumptions (`ASM-###`) and questions (`Q-###`).
   - **G2**: release candidate (`release/X.Y`, package version `X.Y.Z-rc.N+<sha>`, the commit SHA), UAT results (pass/fail per MTS), defects fixed (with their backport PRs) and open, test report and security report summaries, medium findings needing acceptance, CRs implemented, documentation status.
   - **G3**: deployment plan summary, staging/TEST proof (deploy, rollback, restore results), runbook and monitoring readiness, production cost, go-live checklist, rollback criteria, the exact release step for the release manager (version and SHA for the `release-tag` workflow), and who approves the `production` environment (team: prod-approvers, not the author; solo: you).
3. Commit the report on the phase branch, open the phase PR to `main` with auto-merge, and set the gate pending: `state.py gate <G> pending --by orchestrator`. Then `python sdlc/tools/events.py emit --type gate.ready --role orchestrator --ids <G> --note docs/gates/<G>-report.md` so the dashboard links the report.

## Present (planned stop)

End the turn with a short message: what is ready, where the report is, the decisions needed, and the exact reply format:

```
<G> approved
<G> approved-with-changes: <list>
<G> rejected: <reason and phase to return to>
```

Also include every open `Q-###` (`Q-003: A`) so the human answers everything at once. Tell them they can also decide in the dashboard (Decisions view) or with a file `context/team/<date>-decision-<G>.md`.

## Apply the decision

1. The decision is recorded by a person: the `UserPromptSubmit` hook (Claude Code, Factory Droid, GitHub Copilot) records a chat reply in this format (check `state.py status`); the dashboard records its own decisions; a decision file in `context/team/` is recorded by the human with the dashboard or `state.py gate` in their own terminal. Never run `state.py gate <G> approved|approved-with-changes|rejected` yourself (the guard blocks it). If you only have the decision as text without a record, ask the human to record it.
2. Append the decision (date, person, verbatim text, path of the decision file) to the report's "Decision" section.
3. Outcome:
   - `approved` → G1: set ADRs and UCs to `accepted`, start `implementation`. G2: start `deployment`. G3: give the release manager the release step from the report (Actions → `release-tag` → version and SHA), then follow `sdlc-deployment` step 11.
   - `approved-with-changes` → one `CR-###` per change via `sdlc-change-request`; continue to the next phase while CRs are implemented, unless a CR is a one-way door.
   - `rejected` → `state.py set-phase <named phase>`, create Backlog tasks from the reasons (label `phase:<named phase>`), rework, and prepare the gate again.
