# Git and GitHub standard

Identical in every project. One branch model and one release path; the collaboration profile only decides who approves. Enforced locally by `sdlc/hooks/` and the factory guard hook (Claude Code, OpenAI Codex, GitHub Copilot), and on GitHub by the rulesets and environments that `sdlc/tools/github_setup.py` applies (CI: `.github/workflows/sdlc-checks.yml`).

## Collaboration profiles

Chosen at intake (`state.py init --collaboration team|solo`), stored in `.sdlc/flow.json`, shown by `python sdlc/tools/flow.py show`. Only a human changes it (`flow.py set`); switching `team` → `solo` weakens controls and is a one-way door.

| | `team` (company flow) | `solo` (you own the repository) |
|---|---|---|
| Branches, PRs, squash, checks, release path | as below | as below |
| Human approvals on `main` | 1 (2 when `--regulated`) from someone other than the author and the last pusher | none required |
| Human approvals on `release/*` | 2 | none required |
| Code owners (`.github/CODEOWNERS`) | required review | not used |
| `sdlc/review` status (reviewer subagent) | informational | required check |
| Who merges | the author (agent or person) after approval and green checks; agents enable auto-merge once branch protection is verified | the agent enables auto-merge once branch protection is verified; it merges when checks are green |
| Who creates `release/*` and `v*` tags | `release-managers` team | you (repository admin) |
| Production approval | `prod-approvers`, never the author (prevent self-review) | you |
| Ticket ID in every PR title | yes (`ticket-check`) | `feat`, `fix`, `refactor`, `perf`, `test` |
| Company ticket IDs (`ABC-123`) | `flow.py set --ticket-pattern 'ABC-\d+'` | optional |

Agents never approve a pull request (`gh pr review --approve` is blocked) and never create `release/*` branches or `v*` tags; they prepare the exact commands for the human.

## Model

One trunk, `main`: every piece of work starts from it and returns to it through a pull request. For a release, a release manager cuts `release/X.Y` from `main`; the version is stabilized there while work continues on `main`. Only a tag `vX.Y.Z` on `release/X.Y` reaches production, and the package deployed is the one built once from that commit and tested.

Five rules:
1. **Everything through a pull request.** Nobody pushes to `main` or `release/*`; the rulesets reject it.
2. **Always squash merge.** One PR = one commit on the target branch; its message is the PR title.
3. **Fix on `main` first, then copy to the release** (label `backport release/X.Y`). Exception: an urgent production bug in code that is already different on `main` (scenario 5).
4. **Every fix made on `release/*` also reaches `main`**, or the PR says why it does not apply (`On main: #123` or `On main: n/a: <reason>`; CI checks it).
5. **Branches per version, never per client.** Client differences are configuration, feature flags, extension points, or modules in the same code.

## Branches

| Branch | Purpose | From | Into | Lives | Created by |
|---|---|---|---|---|---|
| `main` | current development, always green and runnable | — | — | always | — |
| `feature/<ID>-<slug>` | a feature, a document deliverable, a phase's docs | `main` | `main` | days | agent or developer |
| `fix/<ID>-<slug>` | a bug fix (also of a released version, scenario 4) | `main` | `main` | hours–days | agent or developer |
| `release/X.Y` | stabilization and maintenance of version X.Y | `main` | — | while any client runs X.Y | release manager (human) |
| `hotfix/<ID>-<slug>` | urgent production fix when `main` already differs | `release/X.Y` | `release/X.Y` | hours | agent or developer |
| `backport/<PR>-to-release/X.Y` | copy of a fix from `main` | `release/X.Y` | `release/X.Y` | hours | `backport` workflow |

- `<ID>` is required: a factory ID (`UC-012`, `BUG-031`, `CR-004`, `FB-007`, `TASK-021`, see `traceability.md`) or the company ticket (`ABC-12`) when `ticket_pattern` is set. Slug: lowercase, digits, hyphens, at most 5 words.
- Documentation phases use one branch per phase named after the phase task: `feature/TASK-005-requirements`.
- Before you start, answer two questions: where do I branch from, and where does the PR go? Almost always: from `main`, to `main`.

## Commits and PR titles — Conventional Commits 1.0

```
<type>(<scope>): <subject> [<ID>]

<body: what and why, wrapped at 100 chars>

Refs: UC-012, REQ-004
Checkpoint: CP-007
BREAKING CHANGE: <description>          (only when applicable; also add ! after scope)
```

- Types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`. Subject imperative, lowercase start, no trailing period, header at most 72 characters.
- `scope`: module or bounded context from the architecture (`auth`, `billing`, `infra`, `docs`).
- On a work branch commit as often as you like ("wip" is fine in the body); the **PR title** becomes the single commit on `main`, so it must be a valid header with the ticket ID (team: every type; solo: `feat`, `fix`, `refactor`, `perf`, `test`).
- Exception, Dependabot (`.github/dependabot.yml`): a PR opened by `dependabot[bot]` from a `dependabot/*` branch is linted with `git_lint.py --bot` (CI decides from the PR author and branch, never from the title). The bot's header may exceed 72 characters (`build(deps): Bump the mobile-minor-patch group in /mobile with 12 updates`; NuGet headers have no scope: `build: Bump coverlet.collector from 6.0.4 to 10.1.0`), needs no ticket ID in either profile, and its body lines may exceed 100 characters; type, scope syntax and no trailing period still apply, and the subject starts lowercase except for the bot's own capital `Bump ` (accepted only with `--bot`). Commits a person adds to such a branch follow the normal rules above where practical. See `sdlc/REFERENCE.md` section 8 and `docs/06-quality/ci.md`.
- Agents add `Co-authored-by:` only if the platform does so by default; never invent authors.
- Message text on the command line goes where no shell expands it: in single quotes on one line (`git commit -m 'docs(infra): describe the apply step [TASK-012]'`, `gh pr create --title '<header>' --body-file <file>`; ASCII only, not starting with `-`, in PowerShell a text of several words), in bash as a heredoc with a quoted tag for `-F -` (`git commit -F - <<'EOF'`), in PowerShell as a here-string `@'...'@`, or in a file (`git commit -F <file>`, `--body-file <file>`), which always works. An apostrophe cannot stand inside bash single quotes (`it's` ends the text there): such a message goes in `-F - <<'EOF'` or in a file. The guard takes such text out only when the command line holds nothing but the message command (`git commit`/`tag`/`notes`/`merge`, `gh pr`/`issue`), `cd <folder>`, and `git add`/`status`/`push`/`switch`/`checkout`/`fetch`/`pull`/`restore`/`stash`, joined by `;`, `&&`, `||`, or line breaks, each with options from the closed lists only, spelled in full and with a value as a word of its own (`--base main`, not `--base=main`; `-q -a`, not `-qa`); with anything else on the line (`npm test`, a pipe, a redirect, a comment, another option) the whole line is checked as before. The guard checks text in double quotes, in `$( )`, and in a `@"..."@` here-string like a command, because the shell expands it, so a message that names a guarded command (an infrastructure apply, a package publish) is refused there (`sdlc/REFERENCE.md`, paragraph "Guard sprawdza komendy", has the lists).

Examples: `feat(auth): add password reset via email link [UC-012]` · `fix(billing): round VAT per line item [BUG-007]` · `docs(requirements): write software requirements [TASK-005]`

## Pull requests

- Body: `.github/pull_request_template.md`, every section filled; "n/a" with a reason instead of deleting a section.
- Size: under 400 changed lines excluding generated files; split larger work, hide unfinished features behind a disabled feature flag and merge them in slices.
- Before merge: required checks green, conversations resolved, the reviewer subagent's result posted (comment + `sdlc/review` status), approvals required by the profile.
- Merge: `gh pr merge <n> --squash --auto --delete-branch`, and only when `python sdlc/tools/github_setup.py check` passes (without branch protection `--auto` merges at once, before review). Never `--merge`, `--rebase`, or `--admin`.
- Keep the branch current: `git fetch origin && git rebase origin/main`, then `git push --force-with-lease` (only on your own work branch), or "Update branch" on GitHub. Resolve conflicts on your branch, never on `main`.

## Developer scenarios

| # | Situation | Branch from | PR to | Then |
|---|---|---|---|---|
| 1 | New feature | `main` | `main` | — |
| 2 | Bug in unreleased code | `main` | `main` | — |
| 3 | Prepare a release (release manager) | `main` → `release/X.Y` | — | build once → TEST → tag → PROD |
| 4 | Bug in a version on TEST or PROD | `main` | `main` | label `backport release/X.Y` → workflow opens the copy PR |
| 5 | Urgent production bug, `main` already differs | `release/X.Y` (`hotfix/…`) | `release/X.Y` | tag `vX.Y.(Z+1)`, deploy, then the fix on `main` (`git cherry-pick -x <sha>`) or "n/a" |
| 6 | Backport failed (conflict) | `release/X.Y` (`fix/…`) | `release/X.Y` | write the fix for that version's code; link the PR on `main`; never copy other changes from `main` |
| 7 | My branch conflicts with `main` | — | — | rebase on your branch, `--force-with-lease` |

Scenario 4 in detail: branch `fix/<ID>-<slug>` from `main`, change only what fixes the bug (no refactoring "on the way"), PR to `main` with label `backport release/X.Y` (one label per supported version), squash merge; the `backport` workflow opens `backport/<PR>-to-release/X.Y`; its reviewer checks only that it contains nothing but the fix; after the merge a new release candidate goes to TEST.

## Releases and tags

1. **Cut.** Everything for the release is on `main`; unfinished work is behind disabled flags. The release manager: `git switch main && git pull && git switch -c release/X.Y && git push -u origin release/X.Y`.
2. **Build once.** CI builds the package from the newest commit on `release/X.Y`, versions it `X.Y.Z-rc.N+<sha>`, stores it with a build attestation (`sdlc-deployment`).
3. **TEST.** That package is deployed to TEST/UAT (environment `test`). Fixes follow scenario 4; each merge to the release gives `rc.N+1`.
4. **Accept and tag.** Tag exactly the commit whose package was accepted, not the newest commit on the branch. Run the `release-tag` workflow (Actions → release-tag → Run workflow, version and full SHA); it checks the version format, that the commit is on the matching `release/X.Y`, that the tag does not exist, and that all checks passed, then creates the annotated tag and the GitHub Release with generated notes. Never create a tag in the GitHub "Draft a new release" form (it tags the branch tip with a lightweight tag).
5. **PROD.** The tag starts `deploy-production.yml`; it does not build: it fetches the tested package, verifies its attestation, and waits for approval in the environment `production` (on a private repository with GitHub Pro or Team the environment has no required reviewers, so creating the `v*` tag, limited to admins by `protect-tags`, is the approval).
6. **Changelog.** After the tag exists, whoever cut the release (release manager; solo: the owner) opens a PR to `main` from a branch off `origin/main`: `git fetch --tags && python sdlc/tools/changelog.py assemble --version X.Y.Z --ref vX.Y.Z`. `--ref` takes only the fragments that are also in the tag's tree, so fragments of features merged to `main` between the cut and the tag stay in `changes/unreleased/` for the next release; the fragments taken are moved into `## [X.Y.Z] - <date>` and deleted. For a patch tag `vX.Y.Z` the same command takes the backported fix fragments (the 1.0.0 fragments are already gone from `main`); add `--only <ID>` (repeatable) when the release fix is a separate change (scenario 6). The PR changes only `CHANGELOG.md` and `changes/`, so it needs no fragment.

Numbering: `vMAJOR.MINOR.PATCH` (SemVer). `release/1.4` → `v1.4.0`, hotfixes `v1.4.1`, `v1.4.2`; the next release from `main` → `v1.5.0`; a breaking change → `v2.0.0`. `0.x` until the first production release (`v1.0.0` from `release/1.0`). A `v1.4.x` tag lies only on `release/1.4`. Tags are annotated, never moved or deleted: a mistake is a new number. Checkpoint tags `cp/CP-###` (on `main`) are not release tags.

Maintenance: `release/X.Y` lives while any client runs X.Y; support at most two versions (current and previous). When nobody runs X.Y, the release manager deletes the branch; tags stay (`git switch -c release/X.Y vX.Y.Z` recreates it). Release often: the longer `main` and a release diverge, the more fixes are written twice.

`CHANGELOG.md` follows Keep a Changelog, but a PR does not edit it: every PR that changes code adds a fragment file `changes/unreleased/<ID>-<slug>.md` (`python sdlc/tools/changelog.py new`; run `changelog.py check` before the push, CI does not; PRs with only documents, task specs, or board changes need none), and step 6 of "Releases and tags" runs `changelog.py assemble --version X.Y.Z --ref vX.Y.Z` after the tag to move that release's fragments into a dated section (details: `sdlc/standards/documentation.md`). The GitHub Release notes list the PRs since the previous tag.

## GitHub configuration

Applied by a repository admin with `python sdlc/tools/github_setup.py apply` (preview: `plan`; drift: `check`). Settings: squash merge only, PR title as the squash commit title, delete head branches, auto-merge allowed.

| Ruleset | Applies to | Rules | Bypass |
|---|---|---|---|
| `protect-main` | `main` | PR required with the profile's approvals, stale approvals dismissed, (team) code owners and last-push approval, conversations resolved, squash only, required checks, no force-push, no deletion | nobody |
| `protect-release` | `release/*` | the same with the release approval count | nobody |
| `release-creation` | `release/*` | only creation and deletion | team: `release-managers`; solo: repository admins |
| `protect-tags` | `v*` | creation, update, deletion | team: `release-managers` + release app; solo: admins + the release workflow (GitHub Actions on a personal repository; on an organization repository GitHub accepts only an installed app, so set `release_app_id` or only admins can tag) |

Environments: `test` (deployments from `release/*`), `release-tagging` (approval by `release-managers`), `production` (only `v*` tags; team: `prod-approvers` with prevent self-review; solo: you). Team roles: `developers` (Write), `release-managers` (Maintain, 1–2 people), `prod-approvers` (2–3 people), `admins` (configuration; they do not bypass `protect-main` or `protect-release`). Code owners (team): `python sdlc/tools/github_setup.py codeowners` writes `.github/CODEOWNERS` (CI/CD, infrastructure, client configuration, and the factory itself need a release manager).

Regulated markets (finance: KNF, DORA, PCI DSS): `flow.py set --regulated` (2 approvals on `main`), an empty bypass list on `protect-main` and `protect-release`, the audit log streamed to long-term storage, and an emergency procedure (hotfix through scenario 5 with on-call reviewer and approver; break-glass bypass only by a time-limited admin grant, reviewed within 1–2 working days). Go through the list with compliance before switching rulesets to Active.

## Issues

Use `.github/ISSUE_TEMPLATE/`. Labels: `type:feature|bug|change-request|checkpoint|decision`, `backport release/X.Y`, `phase:<name>`, `priority:p0..p3`. The issue title starts with the ID: `CP-007: Password reset flow ready for review`.
