---
name: sdlc-manual-testing
description: Writes manual test scenarios (MTS) for client user acceptance testing, prepares the UAT environment and log, and processes UAT results into defects or change requests before gate G2. Use in phase `acceptance`, or when manual test scenarios are needed for a use case.
---

# Manual testing and UAT

Goal: the client's testers verify every UC by hand and record results. Lead subagent: `qa-engineer`. Outputs in `docs/07-manual-testing/`.

## Steps

1. Branch `phase/09-acceptance`. Read UC files, user guide, checkpoints, and the test report.
2. **Scenarios**: allocate `MTS-###` IDs; write `MTS-###-<slug>.md` from [assets/mts.md](assets/mts.md), in the docs language, for a tester who has never seen the code. At least one MTS per UC (main flow); add MTS for important alternative/error flows and business rule boundaries, and end-to-end journeys per role.
3. **Index** `index.md`: MTS table with covered UCs, role, priority, estimated time; recommended execution order.
4. **UAT environment**: tag a release candidate `v0.<n>.0-rc.<k>` on `develop`; the tester runs it with `./run.sh setup && ./run.sh dev` or on staging if already deployed. Document access, demo accounts per role, and data reset (`./run.sh seed`).
5. **UAT log** `uat-log.md`: table MTS → tester, date, build, result (pass / fail / blocked), defect ID, comment — empty, ready for the client.
6. `python sdlc/tools/trace_check.py --write` — every UC covered by an MTS.
7. **Review**: `business-analyst` checks scenarios follow the UCs and are understandable for a non-technical tester.
8. Run `sdlc-gate-review` to prepare **G2** and send the UAT package (index, log, environment instructions). Planned stop.
9. **When results arrive**: record them in `uat-log.md`; each fail → `BUG-###` (fix via `sdlc-implementation`, re-test the MTS); each "works but should be different" → `sdlc-change-request`. Repeat until all MTS pass or the client accepts open items, then record G2.

## Done when

The DoD for `acceptance` in `sdlc/process.md` is met and G2 is approved.
