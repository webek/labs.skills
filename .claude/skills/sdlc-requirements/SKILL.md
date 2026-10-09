---
name: sdlc-requirements
description: Writes the software requirements specification - functional requirements (REQ), non-functional requirements (NFR) per ISO 25010, glossary, and personal data inventory - from the project brief. Use in phase `requirements` or when requirements must be added or clarified.
---

# Requirements

Goal: a complete, testable list of what the system must do and how well. Lead subagent: `business-analyst`. Outputs in `docs/01-requirements/`.

## Steps

1. Read `docs/00-discovery/brief.md`, `interview.md`, `assumptions.md`.
2. **Functional requirements.** Derive from goals, roles, and scope. One behavior per requirement. Allocate IDs with `state.py next-id REQ` (the orchestrator allocates a block before delegating).
3. **Non-functional requirements.** Walk the ISO 25010 categories: performance efficiency, compatibility, usability (incl. WCAG 2.2 AA), reliability (availability, backup, RPO/RTO), security, maintainability, portability, plus privacy/compliance from the brief (GDPR, NIS2 NFRs from `sdlc/standards/security-compliance.md`). Write "Not applicable — <reason>" for categories that do not apply.
4. Write `requirements.md` from [assets/requirements.md](assets/requirements.md). Each item:
   - heading `### REQ-001 — <title>` (exactly this form; the checker parses it),
   - `Statement:` "The system shall …" (or "<Role> can …"),
   - `Acceptance:` measurable criterion (numbers, not "fast" or "easy"),
   - `Priority:` must / should / could (MoSCoW), `Source:` brief section, interview question, or `ASM-###`,
   - `Status:` draft | accepted | withdrawn.
5. **Glossary** `glossary.md`: every domain term used in requirements, in the client's language, one definition each.
6. **Data inventory** `data-inventory.md` from [assets/data-inventory.md](assets/data-inventory.md): every personal data category with purpose, legal basis, source, storage, retention, access, processors. Add privacy NFRs that the inventory implies (retention jobs, export, erasure).
7. **Review**: `qa-engineer` checks testability of every `Acceptance:`; `solution-architect` checks feasibility of NFR targets. Fix findings.
8. `python sdlc/tools/trace_check.py --write`.

## Quality rules

- No solution design in requirements ("use Redis" belongs in an ADR).
- No ambiguous words without numbers: fast, simple, user-friendly, secure, scalable.
- Every brief goal maps to at least one `REQ`; every `must` from the interview appears.

## Done when

The DoD for `requirements` in `sdlc/process.md` is met and the trace check passes. Continue with `sdlc-use-cases`.
