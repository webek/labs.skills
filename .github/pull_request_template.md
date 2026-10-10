## Ticket
<!-- Title format: <type>(<scope>): <subject> [ID]. The ID is the ticket: UC-###, BUG-###, CR-###, TASK-###, or the company ticket (ABC-123). -->
- Refs: <!-- UC-###, REQ-###, CR-###, BUG-###, ABC-123 -->
- ADRs: <!-- ADR-#### or n/a -->
- Checkpoint: <!-- CP-### or n/a -->

## What and why
<!-- 2–5 sentences. -->

## How to test
<!-- Steps a reviewer can follow; new/changed tests with UC tags; how they were run; results. -->
- [ ] `./run.sh lint` passes
- [ ] `./run.sh test` passes
- [ ] `./run.sh dev` starts

## Copy to release
<!-- Fix of a released version? Add the label `backport release/X.Y` before merging (sdlc/standards/git.md, scenario 4). -->
- [ ] Not applicable (new feature or code not released yet)
- [ ] Label `backport release/X.Y` added

## Release PR
<!-- Only for PRs to release/*: the same fix on main, or why it does not apply. -->
On main: <!-- #123 or n/a: <reason> -->

## Documentation
- [ ] Module docs / UC / user guide updated (or n/a: reason)
- [ ] Generated reference (API, schema, config) regenerated (or n/a)
- [ ] `CHANGELOG.md` updated under `[Unreleased]`
- [ ] `python sdlc/tools/trace_check.py` passes

## Security and privacy
<!-- Input validation, authorization, personal data, secrets, new dependencies and licenses. "n/a: reason" if none. -->

## Risks and rollback
<!-- What could break; how to revert (one squash commit); migrations; feature flag. -->

## Review
<!-- The reviewer subagent posts its result as a comment and the `sdlc/review` status. team: a different person approves; solo: you merge after green checks. -->
