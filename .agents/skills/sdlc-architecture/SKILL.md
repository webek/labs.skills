---
name: sdlc-architecture
description: Designs the solution architecture - technology selection, arc42 document, C4 diagrams, ADRs, infrastructure and deployment design, STRIDE threat model, and monthly cost estimate. Use in phase `architecture`, or when a significant technical decision must be made or recorded as an ADR.
---

# Architecture

Goal: a design that satisfies every REQ/NFR within budget, with every significant choice justified. Lead subagent: `solution-architect`; `security-auditor` writes the threat model. Outputs in `docs/03-architecture/`.

## Steps

1. Read brief, requirements, data inventory, use-case index, and existing client systems.
2. **Technology selection** `tech-selection.md`: for each layer (frontend, backend, data, messaging, auth, hosting, CI/CD, observability) compare at least two options in a scored table. Criteria and weights: fit to NFRs, client constraints and skills, total cost (licenses + hosting), maturity and support, security record, license (no copyleft without a `Q-###`), hiring/maintainability. Prefer boring, widely-supported technology. Write one ADR per layer decision.
3. **Architecture document** `arc42.md` from [assets/arc42.md](assets/arc42.md). Diagrams in Mermaid under `diagrams/`: C4 context and container (required), component for complex containers, ER model, sequence diagrams for the 3 riskiest UCs, deployment diagram.
4. **Module map**: assign every UC to a module (bounded context); fill the `Module:` line in each UC file. This fixes the `scope` names used in commits.
5. **ADRs** `adr/ADR-####-<slug>.md` from [assets/adr.md](assets/adr.md), `Status: proposed` until G1, then `accepted`. Mandatory ADRs: architecture style, each technology layer, repository layout (`src/`, `tests/`, `infra/`), authentication, ASVS level, hosting region, NIS2 applicability, test strategy.
6. **Threat model** `threat-model.md` from [assets/threat-model.md](assets/threat-model.md) (security-auditor): STRIDE per container and trust boundary; each threat `### RISK-### — <title>` with likelihood, impact, `Mitigation:` mapped to NFR/ADR/UC. DPIA in `docs/06-quality/compliance/dpia.md` if the data inventory screening says required.
7. **Infrastructure and deployment design** in arc42 §7: environments (local, dev/staging, production), hosting, CI/CD flow, secrets management, backup, monitoring, scaling.
8. **Data migration** (when the brief lists existing systems or data): sources, volumes, mapping to the ER model, cleansing rules, personal data handling (data inventory), tooling, dry run on TEST with reconciliation counts, cut-over plan and fallback; record the approach in an ADR (`Covers:` the related REQ/NFR) and add the migration as UCs or tasks for implementation.
9. **Client variants** (when several clients use the product): configuration, feature flags, extension points, or client modules in the same code, never client branches (`sdlc/standards/git.md`, rule 5); record the mechanism in an ADR.
10. **Cost estimate** `cost-estimate.md`: monthly running cost per environment (itemized, with source prices and date) and development effort per module. Exceeding the brief budget is a one-way door → `Q-###`.
11. **Review**: `security-auditor` reviews the design against the threat model; `developer` reviews for buildability; `devops-engineer` reviews infrastructure. Fix findings.
12. `python sdlc/tools/trace_check.py --write`.

## Done when

The DoD for `architecture` in `sdlc/process.md` is met. Continue with `sdlc-ux-mockups`.
