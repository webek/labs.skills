---
name: sdlc-retrospective
description: Runs a project retrospective from the factory's own records - activity log, Backlog tasks, gates, checkpoints, CRs, bugs, blocked items, guard blocks - and turns lessons into concrete improvement proposals for the factory template (skills, agents, standards, tools). Use after go-live (G3), at the end of a long phase, or when the user asks what to improve in the factory.
---

# Retrospective

Goal: each project makes the factory better. Lead: the orchestrator (main session) with `business-analyst` for the client-facing part. Output: `docs/retrospective.md` in the docs language (client-facing summary) and `context/team/<date>-factory-lessons.md` in English (proposals for the factory template).

## Steps

1. Collect facts, not impressions:
   - `python sdlc/tools/events.py tail -n 2000` → time per phase, subagent runs per role, gaps without activity.
   - `backlog task list --plain` and completed tasks → tasks reopened, tasks labelled `blocked` or `needs-decision` and for how long, tasks split later.
   - `python sdlc/tools/state.py status`, `docs/gates/*-report.md` → gate outcomes (approved-with-changes, rejected and why).
   - `docs/changes/` → CRs after G1 (their sources: client, UAT, checkpoint, FB) and BUGs (found where: review, CI, verification, UAT, production).
   - `gh pr list --state merged --limit 200 --json number,title,createdAt,mergedAt,reviews` → PR size, time to merge, review rounds.
   - `.sdlc/decisions-pending.md` → one-way doors asked and time to answer.
2. Write `docs/retrospective.md` from [assets/retrospective.md](assets/retrospective.md): what went well, what slowed the project, numbers, and agreed actions for the client relationship.
3. For each problem that came from the factory itself (a missing instruction, an unclear template, a tool that failed, a check that blocked good work or let a defect through), write a proposal in `context/team/<date>-factory-lessons.md`: the evidence (IDs, PRs, events), the change (file in the template: skill, agent, standard, tool), and how to test it. Do not edit the factory files of this project for it.
4. Tell the user where the proposals are and that they are applied in the factory template repository (`sdlc/GUIDE.md`, section "Rozwój samej fabryki"), then copied to projects through a PR.

## Done when

Both files exist with evidence for every statement, and every factory problem has a proposal with its target file.
