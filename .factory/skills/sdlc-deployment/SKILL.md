---
name: sdlc-deployment
description: Plans and automates deployment - environments, infrastructure as code, build-once CI/CD from release branches to TEST and, via v* tags, to production, secrets, monitoring, backup, rollback, data migration, runbook - proves it on TEST/staging, and prepares the production release for gate G3. Use in phase `deployment`, or when CI/CD or infrastructure must be created or changed.
---

# Deployment

Goal: a repeatable, automated path from `release/X.Y` to production in which the package is built once, tested on TEST, tagged, and approved by a human. Lead subagent: `devops-engineer`; `security-auditor` reviews. Outputs in `infra/`, `.github/workflows/`, `docs/08-deployment/`. Requires G2 approved. Release rules: `sdlc/standards/git.md` → "Releases and tags".

## Steps

1. Phase branch `feature/<phase task>-deployment` from `origin/main`. Read arc42 §7, hosting and cost ADRs, NFRs (availability, RPO/RTO, NIS2), security report, and the data migration approach.
2. **Deployment plan** `deployment-plan.md`: target platform, environments (TEST/staging, production) and their differences, release strategy (rolling / blue-green / canary), database migration strategy with rollback, data migration from existing systems (dry run on TEST, reconciliation counts, cut-over and fallback), DNS/TLS, secrets management, backup and restore, monitoring/alerting/logging, scaling, cost per month. Hosting not yet decided or paid → `Q-###` (one-way doors #2, #5, #8); continue with everything else.
3. **Infrastructure as code** in `infra/` (Terraform/OpenTofu, Bicep, or the ADR tool): parameterized per environment, remote state, no secrets in code, Trivy/IaC scan in CI. Agents write and validate (`plan`, `validate`); `apply` runs only in CI after approval (guarded by `sdlc/tools/guard_command.py`).
4. **Pipelines** in `.github/workflows/` (the factory's `sdlc-checks.yml`, `backport.yml`, and `release-tag.yml` already exist):
   - `ci.yml` (from implementation): build, test, scans on PRs to `main` and `release/**`.
   - `build-release.yml`: on push to `release/**` → build the package once, version `X.Y.Z-rc.N+<short-sha>` (X.Y from the branch, Z = next patch), SBOM, build provenance attestation (`actions/attest-build-provenance`), store it in the artifact registry, deploy it to the environment `test`, smoke tests, ZAP baseline.
   - `deploy-production.yml`: on push of a tag `v*.*.*` and on `workflow_dispatch` with input `tag` (the `release-tag` workflow starts it when it tags with the default token). It does not build: it resolves the tag's commit, fetches the package built from that commit, verifies its attestation (`gh attestation verify`), and deploys it in the environment `production` (required reviewers; team: prevent self-review), with migrations, smoke tests, and automatic rollback on failed health checks.
   - Add the package check to `release-tag.yml` at the marked step (the package built from the SHA exists).
   - Ask a human to add the new job names to the required checks (`flow.py set --add-check <name>`, then `github_setup.py apply`).
5. **Observability**: health and readiness endpoints, structured logs without personal data, metrics, alerts for availability and error rate, security event logging (NIS2 if applicable).
6. **Runbook** `runbook.md`: deploy, rollback, restore from backup, rotate secrets, scale, hotfix path (scenario 5 of the git standard, `sdlc-maintenance`), emergency change procedure (team: on-call reviewer and prod approver; break-glass only by a time-limited admin grant, reviewed afterwards), common incidents and responses, GDPR breach procedure (72 h), NIS2 reporting (24 h / 72 h) if applicable, contacts.
7. **Environments** `environments.md`: URLs, resources, owners, access, config differences (no secret values), the GitHub environments `test`, `release-tagging`, `production` and who approves each. **Releases** `releases.md`: supported versions (current and previous), their `release/X.Y` branches, the clients running each.
8. **Prove on TEST/staging**: a release candidate from `release/1.0` deployed by `build-release.yml`, smoke and MTS sample, rollback and backup restore tested once, data migration dry run; record results and the accepted commit SHA in the deployment plan. Run `python sdlc/tools/github_setup.py check`; drift → ask the admin to apply.
9. **Review**: `security-auditor` (hardening, secrets, TLS, access, GitHub controls), `solution-architect` (matches architecture and cost).
10. Run `sdlc-gate-review` for **G3**. Planned stop. Release tags, production approvals, and DNS changes are human actions.
11. After G3 approval: the release manager runs the `release-tag` workflow with version `1.0.0` and the accepted SHA from `release/1.0`; it creates `v1.0.0` and the GitHub Release, and `deploy-production.yml` waits for the production approval. Verify smoke results. Then, in a PR to `main` from a branch off `origin/main` after `git fetch --tags`, run `python sdlc/tools/changelog.py assemble --version 1.0.0 --ref v1.0.0` (moves the fragments that are in the tag's tree into `[1.0.0]`; fragments merged to `main` after the cut stay for the next release; step 6 of "Releases and tags" in `sdlc/standards/git.md`), and update `docs/handover.md` and `releases.md`.

## Done when

The DoD for `deployment` in `sdlc/process.md` is met, G3 is approved, and the release is verified.
