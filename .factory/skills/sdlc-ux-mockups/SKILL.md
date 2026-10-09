---
name: sdlc-ux-mockups
description: Produces the UX specification and a clickable HTML prototype covering every use case with a UI, ready for client review at gate G1. Use in phase `ux`, or when screens for a new or changed use case are needed.
---

# UX and clickable prototype

Goal: the client clicks through the application before any production code exists. Lead subagent: `ux-designer`. Outputs in `docs/04-ux/`.

Apps without a UI (API, CLI, worker): skip the prototype, write `ux-spec.md` with API examples or CLI transcripts per UC instead, then go to G1.

## Steps

1. Read UC files (UI notes, flows, business rules, error flows), brief (branding, platforms, accessibility), NFRs.
2. **UX spec** `ux-spec.md`: personas from roles, information architecture (sitemap), navigation model, design tokens (colors, typography, spacing from branding), component list, responsive breakpoints, accessibility rules (WCAG 2.2 AA: contrast, focus, keyboard, labels), microcopy tone, and a screen inventory table: screen → UC IDs → states.
3. **Prototype** `prototype/`: static HTML + CSS + minimal vanilla JS, no build step, opens from `prototype/index.html` by double-click.
   - `index.html` lists all screens grouped by role, each with its UC IDs.
   - One HTML file per screen; links and buttons navigate along the UC main and alternative flows.
   - Show empty, loading, error, and validation states (toggle via buttons or separate pages) using the exact messages from the UC business rules.
   - Mobile apps: render inside a phone-size frame; desktop apps: window frame.
   - Use realistic synthetic data in the docs language; never real personal data.
   - Add `data-uc="UC-###"` on each screen's `<main>` so screens trace to UCs.
4. **Self-check**: open every page path-wise (all links resolve, no 404 between files), every UI UC reachable from `index.html`.
5. **Review**: `business-analyst` checks each UC flow is clickable end to end; `qa-engineer` checks accessibility basics. Fix findings.
6. Mark checkpoint `CP-###` "Clickable prototype" (non-blocking), then run `sdlc-gate-review` for **G1**.

## Mockup feedback (`FB-###`)

Reviewers pin comments on prototype screens in the dashboard, or add them by hand from [assets/feedback.md](assets/feedback.md). Each is `docs/04-ux/feedback/FB-###-<slug>.md` with `Screen:`, `Anchor:` (position in % of the screen), `Covers:`, and `Status:` (`open`, `in-progress`, `fixed`, `rejected`, `closed`).

1. The orchestrator collects all `open` items and briefs **one** `ux-designer` with the list, so related comments on the same screen are fixed together.
2. The designer sets `in-progress`, works on branch `docs/FB-###-<slug>` (first ID of the batch), groups items by screen, and fixes the prototype and `ux-spec.md`.
3. Per item: write the **Resolution**, set `fixed` (or `rejected` with the reason), and report `python sdlc/tools/events.py emit --type feedback.fixed --role ux-designer --ids FB-###`.
4. Before G1, fixes go in directly. After G1, an item that changes behavior or scope becomes a `CR-###` (`sdlc-change-request`); the FB links it in **Resolution**.
5. Only a human sets `closed` or reopens an item (`open`).

## Done when

The DoD for `ux` in `sdlc/process.md` is met and the G1 package is sent.
