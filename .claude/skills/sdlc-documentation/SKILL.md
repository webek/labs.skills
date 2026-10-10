---
name: sdlc-documentation
description: Completes the client documentation package - user guide per role, technical documentation matching the code, developer README, docs index, and handover document. Use in phase `documentation`, or when documentation must be brought in line with the code.
---

# Documentation

Goal: the client can understand, use, operate, and extend the application from `docs/` alone. Lead subagent: `technical-writer`. Standard: `sdlc/standards/documentation.md`.

## Steps

1. Phase branch `feature/<phase task>-documentation` from `origin/main`. Inventory `docs/` against the layout in the standard; create a Backlog task (label `phase:documentation`) for each missing or outdated file.
2. **Technical docs match code**: for each module compare `modules/<module>.md` with the source (business rules, endpoints, config, data). Regenerate reference docs (OpenAPI, DB schema, config reference) under `docs/05-implementation/reference/`. Fix drift in the docs; if the code contradicts a UC, raise a `BUG-###` instead of changing the UC.
3. **User guide** `docs/user-guide/`: one chapter per role; each task maps to a UC and has numbered steps, expected results, and screenshots from the running app (`./run.sh dev`, synthetic data). Add getting started, FAQ, troubleshooting, glossary link.
4. **Operations**: confirm `docs/08-deployment/` drafts exist (finalized in deployment).
5. **Developer README** (repo root): purpose, prerequisites with versions, `./run.sh setup && ./run.sh dev`, project layout, how to run tests, contribution rules (link to `sdlc/standards/git.md`: branches from `main`, squash-merged PRs, releases on `release/X.Y`, the collaboration profile of this repository).
6. **Index** `docs/README.md` in the docs language: what each folder contains and reading order per audience (business, user, developer, operations).
7. **Handover** `docs/handover.md` from [assets/handover.md](assets/handover.md).
8. **Review**: `business-analyst` checks the user guide against UCs; `developer` checks technical docs against code. Fix findings.
9. `python sdlc/tools/trace_check.py --phase documentation --write`.

## Done when

The DoD for `documentation` in `sdlc/process.md` is met. Continue with `sdlc-manual-testing`.
