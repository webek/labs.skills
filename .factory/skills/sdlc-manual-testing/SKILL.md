---
name: sdlc-manual-testing
description: Writes manual test scenarios (MTS) for client user acceptance testing, prepares the release candidate on release/X.Y and the UAT environment and log, and processes UAT results into defects (fixed on main and backported) or change requests before gate G2. Use in phase `acceptance`, or when manual test scenarios are needed for a use case.
---

# Manual testing and UAT

Goal: the client's testers verify every UC by hand on a named release candidate and record results. Lead subagent: `qa-engineer`. Outputs in `docs/07-manual-testing/`. Release rules: `sdlc/standards/git.md` → "Releases and tags".

## Steps

1. Phase branch `feature/<phase task>-acceptance` from `origin/main`. Read UC files, user guide, checkpoints, and the test report.
2. **Scenarios**: allocate `MTS-###` IDs; write `MTS-###-<slug>.md` from [assets/mts.md](assets/mts.md), in the docs language, for a tester who has never seen the code. At least one MTS per UC (main flow); add MTS for important alternative/error flows and business rule boundaries, and end-to-end journeys per role.
3. **Index** `index.md`: MTS table with covered UCs, role, priority, estimated time; recommended execution order.
4. **Release candidate**: everything for the first release is on `main` (unfinished work behind disabled flags). Ask the release manager (team) or the owner (solo) to cut the branch, with the exact commands: `git switch main && git pull && git switch -c release/1.0 && git push -u origin release/1.0` (agents never create `release/*`). The CI build of `release/1.0` (when `sdlc-deployment` pipelines exist) produces the package `1.0.0-rc.N+<sha>` and deploys it to TEST; before that, testers run the candidate locally: `git fetch && git checkout release/1.0 && ./run.sh setup && ./run.sh dev`. Record the candidate (branch, SHA, package version) in `uat-log.md`. Document access, demo accounts per role, and data reset (`./run.sh seed`).
5. **UAT log** `uat-log.md`: table MTS → tester, date, build (rc and SHA), result (pass / fail / blocked), defect ID, comment — empty, ready for the client.
6. `python sdlc/tools/trace_check.py --write` — every UC covered by an MTS.
7. **Review**: `business-analyst` checks scenarios follow the UCs and are understandable for a non-technical tester.
8. Run `sdlc-gate-review` to prepare **G2** and send the UAT package (index, log, environment instructions). Planned stop.
9. **When results arrive**: record them in `uat-log.md`; each fail → `BUG-###` fixed as scenario 4 of `sdlc/standards/git.md`: a `developer` branches `fix/BUG-###-<slug>` from `origin/main`, the PR to `main` carries the label `backport release/1.0`, and the `backport` workflow opens the copy PR to `release/1.0` (on a conflict: scenario 6, a fix written for `release/1.0` with "On main: #<PR>"). Each merge to the release gives a new candidate; re-test the MTS on it. Each "works but should be different" → `sdlc-change-request` (usually for the next release). Repeat until all MTS pass or the client accepts open items, then the human records G2.

## Done when

The DoD for `acceptance` in `sdlc/process.md` is met and G2 is approved for a named release candidate.
