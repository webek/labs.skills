---
name: sdlc-maintenance
description: Maintains released versions after go-live - triages production bugs, fixes them on main and backports to release/X.Y, handles urgent hotfixes on the release branch, failed backports, patch releases (vX.Y.Z+1), new minor releases, and the list of supported versions. Use when a bug is reported in a released version, a hotfix or patch release is needed, a backport failed, or a new release should be cut.
---

# Maintenance of released versions

Goal: every fix reaches each supported version it affects and `main`, through the same controls as new work. Leads: `developer` (fix), `code-reviewer`, `devops-engineer` (release pipeline). Rules: `sdlc/standards/git.md` → "Developer scenarios" and "Releases and tags". Supported versions: `docs/08-deployment/releases.md`.

## 1. Triage

1. Record the defect: `state.py next-id BUG`, GitHub issue (template `bug`), line in `docs/changes/bugs.md` with the affected versions (from `releases.md`) and severity. A request for different behavior is a `CR-###` for the next release (`sdlc-change-request`), not a fix.
2. Create the Backlog task (`BUG-### <title>`, type `bug`, label `phase:deployment` or the current phase, `Covers:` the UC), with the branch and the target versions in the description.
3. Pick the scenario:

| Situation | Scenario | Branch | PR to |
|---|---|---|---|
| Bug in a released version, the code on `main` is still comparable | 4 (default) | `fix/BUG-###-<slug>` from `origin/main` | `main`, label `backport release/X.Y` per affected version |
| Urgent production bug and `main` already differs a lot | 5 (exception) | `hotfix/BUG-###-<slug>` from `origin/release/X.Y` | `release/X.Y`, "On main:" filled |
| The backport workflow reported a conflict | 6 | `fix/BUG-###-<slug>-X-Y` from `origin/release/X.Y` | `release/X.Y`, "On main: #<PR on main>" |

## 2. Fix

- Diagnose and plan through `sdlc-bugfix` steps 2–4 (explorer, reproduction, root cause, validated spec with the scenario's branch and base); then the spec's role implements it from `spec.py brief <ID>`. Only the fix and its regression test: no refactoring, renames, or "while I am here" changes; the smaller the diff, the easier the copy.
- `code-reviewer` reviews; for a PR to `release/*` it checks that the PR contains nothing but the fix and that "On main:" names the PR on `main` or says why it does not apply. Team profile: `release/*` needs two human approvals.
- Scenario 4: after the squash merge the `backport` workflow opens `backport/<PR>-to-release/X.Y`; get it reviewed and merged (checks must be green; with the default token, close and reopen that PR to start them).
- Scenario 5: after the release merge, the same fix on `main`: `fix/BUG-###-<slug>` from `origin/main` with `git cherry-pick -x <sha>` or a rewrite, or "n/a: <reason>" in the release PR.
- Scenario 6: never copy other changes from `main` to the release; write the fix for that version's code.

## 3. Patch release

1. Each merge to `release/X.Y` builds a new candidate `X.Y.Z-rc.N+<sha>` and deploys it to TEST (`build-release.yml`). Re-run the affected MTS and smoke tests there; record the accepted SHA.
2. Ask the release manager (team) or the owner (solo) to run the `release-tag` workflow with version `X.Y.(Z+1)` and the accepted SHA (never the newest commit if something was merged after the test). Production waits for approval in the environment `production` (team: prod-approvers, not the author).
3. Update `CHANGELOG.md` with `python sdlc/tools/changelog.py assemble --version <patch version> --ref v<patch version>` after the tag exists (through a PR to `main` from a branch off `origin/main`, after `git fetch --tags`; it takes the fix fragments that are in the tag's tree and still on `main`; add `--only <fix ID>` when the release fix is a separate change; step 6 of "Releases and tags" in `sdlc/standards/git.md`), `releases.md`, and the BUG line (fixed in `vX.Y.Z+1`, PRs).

## 4. New minor release and end of support

- New release from `main`: when the project is still in `deployment`, `state.py set-phase acceptance` opens gates G2 and G3 again (`sdlc/process.md` → "Gates"); the release manager cuts `release/X.(Y+1)`; then `sdlc-manual-testing` (UAT on the candidate) and `sdlc-deployment` steps 8–11 apply. Unfinished features stay behind disabled flags; the release does not wait for them.
- Support at most two versions. When no client runs X.Y any more, the release manager deletes `release/X.Y` (tags stay; `git switch -c release/X.Y vX.Y.Z` recreates it) and you update `releases.md`.
- Release often: a long gap between `main` and the release means fixes written twice.

## Done when

The fix is merged to `main` and to every affected supported `release/X.Y` (or the PR says why not), the patch release is tagged and approved in production, and `bugs.md`, `releases.md`, and `CHANGELOG.md` are current.
