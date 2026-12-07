# Security and compliance standard

Security is designed in, checked on every PR, and audited before acceptance. Findings are tracked like bugs.

## Through the lifecycle

| Phase | Activity | Output |
|---|---|---|
| discovery | Determine compliance scope: personal data? special categories? client is an essential/important entity under NIS2? sector rules (health, finance)? AI features? | brief → Compliance scope |
| requirements | Personal data inventory: what, why (legal basis), where, retention, who accesses | `data-inventory.md`, privacy `NFR-###` |
| architecture | STRIDE threat model per container and trust boundary; choose OWASP ASVS level; DPIA screening | `threat-model.md` (`RISK-###`), ADRs, `compliance/dpia.md` if required |
| implementation | Secure coding rules below; SAST, SCA, secret scan on every PR | CI results |
| verification | Full audit: ASVS checklist, OWASP Top 10, DAST against running app, auth/authz tests, dependency licenses, SBOM | `security-report.md`, `compliance/*` |
| deployment | Hardening, secrets management, TLS, backups, logging and monitoring, incident procedure | `deployment-plan.md`, `runbook.md` |

## Targets

- **OWASP ASVS 5.0**: Level 1 minimum for every app; Level 2 if the app handles personal data, payments, or authentication of external users; Level 3 only when the client requires it. Record the level in an ADR.
- **OWASP Top 10** (web) and **OWASP API Security Top 10** (APIs) are covered by the ASVS checklist and DAST.
- **OWASP Mobile Top 10 / MASVS** for mobile apps; **OWASP LLM Top 10** if the app uses LLMs.
- **No open critical or high findings** at G2. Medium findings need a fix date or written client acceptance.

## GDPR (RODO) — design requirements

Data minimization (collect only what a REQ needs) · legal basis per data category · retention periods enforced in code or jobs · data subject rights supported (access/export, rectification, erasure, restriction) where applicable · consent records if consent is the basis · personal data never in logs, URLs, analytics, or test fixtures · encryption in transit (TLS 1.2+) and at rest for personal data · processors listed (hosting, email, analytics) with location · breach detection and notification procedure in the runbook · DPIA when high-risk processing (large scale, special categories, profiling, monitoring).

## NIS2

NIS2 applies to organizations, not to applications. Ask in discovery whether the client is an essential or important entity (or a supplier to one). If yes, add NFRs for: security event logging and retention, incident detection and reporting support (24 h early warning, 72 h notification), access control and MFA for admins, supply-chain security (SBOM, dependency policy), backup and recovery tests, vulnerability handling. If no, record that in an ADR and keep the baseline.

## Secure coding rules

- Validate all input at the boundary (allow-lists, schemas); encode output for its context.
- Parameterized queries / ORM only; no string-built SQL or shell commands.
- Authorization checked server-side on every request and object (no IDOR); deny by default.
- Use framework auth and vetted libraries; never custom crypto. Passwords: Argon2id or bcrypt.
- Secrets only from environment or a secret manager; `.env.example` lists names, never values.
- Security headers (CSP, HSTS, X-Content-Type-Options, frame-ancestors), secure cookies (HttpOnly, Secure, SameSite).
- Rate limiting on auth and expensive endpoints; account lockout or backoff.
- Dependencies pinned via lock files; no unmaintained or unknown-license packages.
- Errors: generic to users, detailed (without personal data or secrets) in logs.

## Tooling (default; adapt to stack in an ADR)

| Check | Default tool | Where |
|---|---|---|
| SAST | CodeQL (GitHub) or Semgrep | PR |
| SCA / vulnerable dependencies | Dependabot + `npm audit` / `dotnet list package --vulnerable` / `pip-audit` | PR + weekly |
| Secret scan | GitHub secret scanning + gitleaks | PR + pre-push |
| Container / IaC scan | Trivy | PR (if Docker/IaC) |
| DAST | OWASP ZAP baseline + authenticated scan | verification |
| SBOM | Syft (CycloneDX) | release |
| License check | stack license checker | verification |

### Dependency updates

- Every entry in `.github/dependabot.yml`, the factory's own and the ones a project adds, has `ignore: [{dependency-name: "*", update-types: ["version-update:semver-major"]}]`. Dependabot then opens only minor and patch updates. Reason: no reviewer subagent picks up a bot PR, so it never gets the required `sdlc/review` status, and a major bump (a new runtime, database, or framework version) usually breaks the build, so these PRs pile up unmerged.
- A major upgrade is a decision: an ADR (a one-way door when it replaces an accepted technology version, `sdlc/standards/decisions.md`), then a task spec like any other change. A vulnerability that only a major version fixes is planned the same way, from its security alert.
