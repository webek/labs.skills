---
name: sdlc-discovery
description: Runs the discovery phase - analyzes client materials, prepares and records the client interview, and writes the project brief and assumptions. Use in phase `discovery`, or when a client idea or document needs to be understood before requirements are written.
---

# Discovery

Goal: understand the problem well enough that requirements can be written without guessing. Lead subagent: `business-analyst`. Outputs in `docs/00-discovery/`.

## Steps

1. **Analyze input.** Read everything listed by `python sdlc/tools/context.py scan` in `context/` (client materials, team notes, references). Extract: problem, goals, users and roles, features mentioned, constraints, integrations, data, deadlines, budget hints, contradictions, and gaps. If input is existing documentation (a full spec), map it to the brief sections and keep interview questions to gaps and contradictions only.
2. **Research** (optional, only if it changes questions): competitors or similar products, domain regulations, integration APIs. Cite sources in the brief.
3. **Prepare the interview** in `docs/00-discovery/interview.md` from [assets/interview.md](assets/interview.md). Rules for questions:
   - Ask only what the materials do not answer. Group by topic, number them, mark priority `must` / `should`.
   - Every question has a proposed default answer, so the client can reply "OK" to accept it.
   - Always cover: business goal and success metric, user roles, scope out, platforms (web/mobile/desktop/API; for mobile: iOS, Android or both, minimum OS versions, phones and/or tablets, native app or responsive web, device features such as camera, location, push, biometrics, offline use), integrations, personal data and compliance scope (GDPR, NIS2 entity status, sector rules, regulated market such as finance), expected users and load, budget, deadline, hosting preferences, existing systems and data to migrate (sources, volume, quality, cut-over window), several clients or variants of the product, documentation language, branding.
4. **Stop for answers.** Send the questions to the user in one message (this is a planned stop). Tell them they can answer in the chat (`1.2: <answer>`, `OK` accepts the default) or in the dashboard's Questions view, where each interview row appears as `IQ-n.m` with its proposed default, and that they can answer partially; unanswered items become assumptions. Then wait with `questions.py wait` in the background (`sdlc-factory`, Stops and progress).
5. **Record answers** in `interview.md` verbatim with date. Dashboard answers arrive in `context/client/<date>-interview-answers.md` (`questions.py pending`); mark them with `questions.py applied IQ-…` once recorded. For each unanswered question, allocate `ASM-###` and write it in `docs/00-discovery/assumptions.md` (`## ASM-001 — <title>`, `Status: open`, the assumed value, the impact if wrong).
6. **Write the brief** `docs/00-discovery/brief.md` from [assets/brief.md](assets/brief.md). Fill every section. Then `context.py ack --all --used-in "brief.md, interview.md, assumptions.md"` and `context.py register`. Save the client's interview answers to `context/client/` too when they arrive as files or emails.
7. **Set project settings:** `python sdlc/tools/state.py project --docs-language <iso> --app-types <list>`.
8. **Review**: `solution-architect` checks the brief for feasibility gaps (technical constraints, missing integrations); fix findings.

## Done when

The DoD for `discovery` in `sdlc/process.md` is met. Then follow the phase exit protocol and continue with `sdlc-requirements`.
