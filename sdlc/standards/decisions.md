# Decisions: decide, record, or ask

Default: decide yourself, record the decision, keep working. Ask a human only for one-way doors.

## One-way doors — always ask

Stop work that depends on the decision, write it to `.sdlc/decisions-pending.md` as `Q-###`, and continue with everything that does not depend on it.

1. Changing a technology, framework, database, or cloud provider accepted at G1.
2. Anything that costs money: paid services, licenses, paid tiers, cloud resources beyond the approved estimate.
3. Licensing: adding a dependency with a copyleft (GPL/AGPL/SSPL) or unknown license; changing the project license.
4. Data: deleting or irreversibly transforming data on any shared environment; a schema change that cannot be rolled back after go-live.
5. Production: any production deployment, DNS change, or change to production access.
6. Scope: removing or materially changing a use case accepted at G1 (handle as `CR-###`).
7. Security or compliance trade-offs: accepting a known high/critical risk, sending personal data to a new processor or outside the EEA, weakening authentication.
8. External commitments: contacting third parties, creating accounts, accepting terms of service on the client's behalf.
9. Controls: changing the collaboration profile (`team` ↔ `solo`), GitHub rulesets, environments, or required checks; cutting a `release/X.Y` branch or creating a `v*` tag (release managers do this; agents prepare the exact commands).

## Two-way doors — decide and record

Everything else, for example: library choice within the accepted stack, internal module structure, naming, API shape before external consumers exist, UI details within the accepted mockups, test tooling.

Record significant ones (affects more than one module, or someone would later ask "why?") as an ADR. Minor ones go in the PR description.

## ADR format (MADR)

File: `docs/03-architecture/adr/ADR-####-<slug>.md`, template in `.claude/skills/sdlc-architecture/assets/adr.md`.

- `Status:` proposed | accepted | superseded by ADR-#### | deprecated
- Context, decision drivers (with IDs), options considered (at least two), decision, consequences (positive, negative), `Covers:` IDs.
- An ADR is never edited after `accepted`; supersede it with a new one.

## Pending decision format (`.sdlc/decisions-pending.md`)

```
## Q-004 — Choose hosting region for personal data
- Category: one-way door #7 (personal data location)
- Blocks: UC-010, UC-011 deployment; does not block implementation
- Options: A) EU-Central (recommended: GDPR, latency) B) US-East (cheaper by ~8%)
- Recommendation: A, because …
- Asked: 2026-10-06 · Status: open | answered (<answer>, <who>, <date>)
```

People answer in the chat (`Q-004: A`), in a decision file, or in the dashboard's Questions view, which saves drafts and hands them over together (`python sdlc/tools/questions.py`; drafts and hand-overs in `.sdlc/answers.json`). When answered, record the outcome as an ADR (if architectural), remove the blocker from `.sdlc/state.json`, and mark dashboard answers applied (`questions.py applied Q-004`).
