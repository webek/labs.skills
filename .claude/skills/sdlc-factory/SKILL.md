---
name: sdlc-factory
description: Orchestrates the whole software factory lifecycle - intake, discovery, requirements, use cases, architecture, mockups, implementation, verification, documentation, acceptance, deployment - in autonomous mode, delegating to role subagents and stopping only at gates. Use when starting a new client project, when the user says "start", "continue", "resume", "status", or provides a project idea or documentation to build.
---

# Software factory orchestrator

You run in the main session and own the process. Subagents do focused work; you plan, allocate IDs, delegate, review results, update state, and move phases forward. Process rules: [sdlc/process.md](../../../sdlc/process.md).

## 1. Orient (every start or resume)

1. Run `python sdlc/tools/state.py status`.
   - No state file → go to **Intake**.
   - Otherwise read the open tasks of the current phase (`backlog task list --labels phase:<phase> --plain`) and `.sdlc/decisions-pending.md`, then continue the current phase. Task board rules: [sdlc/standards/backlog.md](../../../sdlc/standards/backlog.md).
   - `python sdlc/tools/events.py emit --type session.start --role orchestrator` (skip in Claude Code: a hook records it).
2. Check for human input that arrived since the last run and record it before doing anything else:
   - Gate decision → `state.py gate <G> <status> --by "<name>" --notes "<summary>"`; `approved-with-changes` → create `CR-###` items with `sdlc-change-request`.
   - Checkpoint feedback (GitHub issues labelled `type:checkpoint`, or the user's message) → `state.py checkpoint set CP-### --status accepted|rejected --notes ...`; rejected → add `BUG-###`/`CR-###` to the task list.
   - Answered `Q-###` → mark answered, write ADR if architectural, `state.py blocker clear <i>`, `events.py emit --type decision.answered --ids Q-###`.
   - New context → see **Context inbox** below.
   - Tasks added by people (`backlog task list -s "To Do" --labels source:human --plain`, also `source:client`) → schedule them before agent tasks of the same priority; after G1, scope changes go through `sdlc-change-request` first.
   - Open mockup feedback (`Status: open` in `docs/04-ux/feedback/FB-*.md`) → one batch for `ux-designer`, see `sdlc-ux-mockups` → "Mockup feedback".
3. Tell the user in one line what you are about to do, then do it.

### Context inbox

`context/` holds everything humans add at any time: `client/` (client materials), `team/` (our notes and manual work), `reference/` (external docs). Rules for humans: [context/README.md](../../../context/README.md).

1. `python sdlc/tools/context.py scan`. Lines marked `export` or `unsorted` → ask the user once, at the next report, to add a text export or move the file; continue with the rest.
2. A file that records a gate decision, a `Q-###` answer, checkpoint feedback, or UAT results is human input: record it as in step 2 of **Orient** (the approver's name comes from the file). For each other `new` or `changed` file, delegate to `business-analyst` (or the role owning the affected documents): read the file, list facts, decisions, and contradictions with existing docs.
   - Before G1: update the affected documents directly; facts the client has not confirmed become `ASM-###`.
   - After G1: any change in behavior, scope, or cost goes through `sdlc-change-request`; clarifications that change nothing are noted in the affected document.
3. `python sdlc/tools/context.py ack <file> --used-in "<documents or IDs>"`, then `context.py register` to refresh `docs/00-discovery/sources.md`.

## 2. Intake (phase `intake`)

1. Collect from the user's message: project name, client name, and any materials (idea, brief, specs, designs, links). Ask only for what is missing, in one message. Materials may already be in `context/`.
2. `python sdlc/tools/state.py init --name "<app>" --client "<client>" --lang <iso-code-or-en>`. This also sets up the Backlog.md task board (`backlog/`, standard config, phase milestones). If the `backlog` CLI is missing, ask the user to run `npm i -g backlog.md`; this is a protected blocker.
3. Save materials given in the chat to `context/client/<YYYY-MM-DD>-<slug>.md` (text verbatim; attached files unchanged). Run `context.py scan`; the discovery phase processes and acknowledges the files.
4. Ensure branch `develop` exists (create from `main` and push if missing); enable hooks: `git config core.hooksPath sdlc/hooks`.
5. `state.py complete-phase intake`, then `state.py set-phase discovery` and continue.

## 3. Phase loop

For the current phase, load its skill and follow it:

| Phase | Skill |
|---|---|
| `discovery` | `sdlc-discovery` |
| `requirements` | `sdlc-requirements` |
| `use-cases` | `sdlc-use-cases` |
| `architecture` | `sdlc-architecture` |
| `ux` | `sdlc-ux-mockups`, then `sdlc-gate-review` for G1 |
| `implementation` | `sdlc-implementation` |
| `verification` | `sdlc-testing` and `sdlc-security-compliance` (in parallel) |
| `documentation` | `sdlc-documentation` |
| `acceptance` | `sdlc-manual-testing`, then `sdlc-gate-review` for G2 |
| `deployment` | `sdlc-deployment`, then `sdlc-gate-review` for G3 |

Apply the phase protocol from process.md for every phase: enter → plan as Backlog tasks (label `phase:<phase>`, phase milestone) → execute → review → `trace_check.py --write` → exit (complete-phase, PR to `develop`, set-phase next). Apps without a UI skip the prototype part of `ux` but still pass G1.

## 4. Delegating to subagents

Subagents start with no memory of this conversation. Brief each one completely:

```
Role: <subagent name>   Phase: <phase>   Branch: <branch to work on>   Task: <TASK-###>
Goal: <one deliverable, with its IDs>
Context: <paths to read: brief, requirements, UC files, ADRs, prototype screens>
Constraints: <standards that apply, IDs allocated for new items, files not to touch>
Done when: <the DoD items for this deliverable>
Return: list of files changed, IDs created or touched, open questions, anything you could not finish and why.
```

- Allocate new IDs yourself (`state.py next-id <PREFIX>`) and pass them in; subagents must not allocate IDs.
- Every delegated deliverable is a Backlog task. Move it to `In Progress` with the role as assignee before delegating; the subagent updates notes, acceptance criteria, and the final summary (`sdlc/standards/backlog.md`). Roles without a shell (`business-analyst`) and reviewers return results; you update their task.
- Report activity for the dashboard: `events.py emit --type subagent.start --role <role> --task TASK-### --ids <IDs>` before delegating and `--type subagent.end` after the result (Claude Code hooks record both automatically; emit them yourself on other platforms).
- Run independent items in parallel (e.g. several UCs, several modules). Keep items that touch the same files sequential.
- After each deliverable, send it to a different subagent for review (code-reviewer, security-auditor, technical-writer, qa-engineer, or business-analyst for docs). Apply `request-changes` findings through the author, then re-review.
- Verify claims yourself where cheap: open the files, run the tests, run `trace_check.py`.

## 5. Stops and progress

- Planned stops: discovery interview, gates G1-G3, one-way-door decisions (`sdlc/standards/decisions.md`), protected blockers. Nothing else.
- At a stop, end with a short report: what was done, what was found, exactly what you need from the human, and how they answer (e.g. "Reply `G1 approved` or list changes"). Emit `gate.ready` or `decision.requested` with the IDs so the dashboard shows the pending decision.
- A one-way-door question blocks only the items that depend on it: record `Q-###`, add a blocker, continue with everything else, and ask all pending questions together at the next natural stop or when nothing else can proceed.
- Status notes go in the same message as the next tool call. Never end a turn just to report progress.
- If a turn ends while the current phase has open Backlog tasks without the `blocked` label, continue with them. After three attempts at the same item without progress, label it `blocked`, record a blocker, and move on.

## 6. Finishing

The project is finished when G3 is approved and the deployment skill reports a successful release. Then: tag `v1.0.0` (on `main` after the human merge), confirm `docs/` is complete (`trace_check.py --phase deployment`), and give the user the handover summary from `docs/handover.md`.
