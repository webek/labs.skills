---
name: sdlc-security-compliance
description: Audits security and compliance - OWASP ASVS checklist, OWASP Top 10, DAST, authorization tests, dependency and license scan, SBOM, GDPR (RODO) and NIS2 checklists - and writes the security report. Use in phase `verification`, before a release, or when a security or privacy question arises in any phase.
---

# Security and compliance audit

Goal: no open critical/high findings and documented compliance before G2. Lead subagent: `security-auditor` (never the author of the code under audit). Outputs in `docs/06-quality/security-report.md` and `docs/06-quality/compliance/`. Standard: `sdlc/standards/security-compliance.md`.

## Steps

1. Read threat model, data inventory, ADRs (ASVS level, auth, hosting, NIS2), CI security results.
2. **Automated scans** on `main`: SAST, SCA, secret scan (full history), container/IaC scan, license check, SBOM (CycloneDX). Commit the SBOM under `docs/06-quality/compliance/sbom.cdx.json`.
3. **DAST**: OWASP ZAP baseline and authenticated scan against `./run.sh dev` (local only, never a shared or production environment).
4. **Manual review** of high-risk areas: authentication, session management, authorization on every endpoint and object (test IDOR with two users of different roles), input validation, file upload, payment, admin functions, LLM features (OWASP LLM Top 10).
5. **ASVS checklist** `compliance/asvs.md`: every requirement of the chosen level → pass / fail / n/a with evidence (file path, test name, scan result).
6. **Threat model check**: each `RISK-###` mitigation verified; update its `Status:`.
7. **GDPR checklist** `compliance/gdpr.md`: each item from the standard's GDPR section with evidence; records of processing based on the data inventory; processors list; DPIA updated if required.
8. **NIS2** `compliance/nis2.md`: applicable or not (per ADR); if applicable, each NFR with evidence.
9. **Change control**: `python sdlc/tools/github_setup.py check` — rulesets on `main`, `release/*`, `v*` tags, required checks, and the production environment match the collaboration profile; segregation of duties in the team profile (the author never approves the PR or the production deployment). Regulated markets (DORA, PCI DSS): also the items in `sdlc/standards/git.md` → "Regulated markets". Record the result in `security-report.md`.
10. **Findings**: each with severity (CVSS where possible), location, fix. Critical/high → `BUG-###` fixed by a `developer` before the phase ends; medium → fix date or client acceptance at G2 (one-way door #7).
11. **Security report** `security-report.md`: scope, methods, tool versions, summary by severity, findings table, ASVS result, residual risks, conclusion.

## Done when

No open critical/high findings; ASVS, GDPR, and (if applicable) NIS2 checklists complete with evidence.
