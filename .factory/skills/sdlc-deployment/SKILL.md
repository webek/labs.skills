---
name: sdlc-deployment
description: Plans and automates deployment - environments, infrastructure as code, CI/CD pipelines, secrets, monitoring, backup, rollback, runbook - proves it on staging, and prepares the production release for gate G3. Use in phase `deployment`, or when CI/CD or infrastructure must be created or changed.
---

# Deployment

Goal: a repeatable, automated path from `main` to production, tested on staging, approved by a human. Lead subagent: `devops-engineer`; `security-auditor` reviews. Outputs in `infra/`, `.github/workflows/`, `docs/08-deployment/`. Requires G2 approved.

## Steps

1. Branch `phase/10-deployment`. Read arc42 §7, hosting and cost ADRs, NFRs (availability, RPO/RTO, NIS2), security report.
2. **Deployment plan** `deployment-plan.md`: target platform, environments (staging, production) and their differences, release strategy (rolling / blue-green / canary), database migration strategy with rollback, DNS/TLS, secrets management, backup and restore, monitoring/alerting/logging, scaling, cost per month. Hosting not yet decided or paid → `Q-###` (one-way doors #2, #5, #8); continue with everything else.
3. **Infrastructure as code** in `infra/` (Terraform/OpenTofu, Bicep, or the ADR tool): parameterized per environment, remote state, no secrets in code, Trivy/IaC scan in CI. Agents write and validate (`plan`, `validate`); `apply` runs only in CI after approval (guarded by `sdlc/tools/guard_command.py`).
4. **Pipelines** in `.github/workflows/`:
   - `ci.yml` (exists from implementation): build, test, scans, trace check on PRs.
   - `deploy-staging.yml`: on merge to `develop` (or `main` per ADR) → build artifacts/images once, SBOM, deploy to staging, smoke tests, ZAP baseline.
   - `deploy-production.yml`: on tag `v*.*.*` from `main`, with a GitHub Environment `production` requiring human approval; same artifact as staging; migrations; smoke tests; automatic rollback on failed health checks.
5. **Observability**: health and readiness endpoints, structured logs without personal data, metrics, alerts for availability and error rate, security event logging (NIS2 if applicable).
6. **Runbook** `runbook.md`: deploy, rollback, restore from backup, rotate secrets, scale, common incidents and responses, GDPR breach procedure (72 h), NIS2 reporting (24 h / 72 h) if applicable, contacts.
7. **Environments** `environments.md`: URLs, resources, owners, access, config differences (no secret values).
8. **Prove on staging**: deploy, run smoke and MTS sample, test rollback and backup restore once; record results in the deployment plan.
9. **Review**: `security-auditor` (hardening, secrets, TLS, access), `solution-architect` (matches architecture and cost).
10. Run `sdlc-gate-review` for **G3**. Planned stop. Production deployment, DNS changes, and `main` merges are done or triggered by humans.
11. After G3 approval and the human merge to `main`: tag `v1.0.0`, push the tag (triggers the production workflow, which waits for environment approval), verify smoke results, update `CHANGELOG.md` and `docs/handover.md`.

## Done when

The DoD for `deployment` in `sdlc/process.md` is met, G3 is approved, and the release is verified.
