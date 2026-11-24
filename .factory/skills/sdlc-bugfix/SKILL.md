---
name: sdlc-bugfix
description: Turns any reported defect (a client's message or email, a GitHub issue, a chat message, a failing check, checkpoint or UAT finding) into a reproduced, diagnosed, planned, and reviewed fix - locate, reproduce, root cause, task spec, then code in a fresh session. Use whenever someone says something works wrongly, in any phase, before any code is written.
---

# Bug fix: analysis and plan before code

No code is written for a bug until it is reproduced, its root cause is proven, and a validated task spec exists. The guard enforces the last part: code edits are blocked on a branch without `tasks/<ID>.yaml`. This session coordinates; it does not read large code areas and never edits code. Even a one-line fix goes through steps 2–4; for an obvious cause they are one short delegation.

## 1. Intake (this session)

1. Restate the report in one sentence. Ask only for what blocks reproduction (where: screen, endpoint, environment; which account or data; expected vs actual; since when), in one message with multiple-choice options. A request for different behavior is a change, not a bug: `sdlc-change-request`.
2. `python sdlc/tools/state.py next-id BUG`; Backlog task `BUG-### <title>` with the CLI (type `bug`, label `source:client` or `source:human`, priority from severity) holding the report verbatim, the environment, and the steps. After go-live also `sdlc-maintenance` → 1 (bugs.md line, affected versions, scenario).

## 2. Locate (`explorer`, fast tier)

Brief: the symptom, error text or log line, screen or endpoint. Output at most 15 lines: candidate files with line ranges, the call path, related tests. No opinions about the fix.

## 3. Diagnose (`task-planner`, frontier tier)

Brief: the Backlog task, the report, the explorer's list. The planner:
- **reproduces**: a failing test, or a command with the observed wrong output, run through `run_capture.py`. Cannot reproduce → stop and return the missing facts as questions; no speculative fix.
- names the **root cause** with evidence (file:line, the wrong assumption) and why the existing tests missed it;
- checks the **blast radius**: other callers of the same code; data already written wrong (a migration or a cleanup script is a one-way door → `Q-###`); security or personal data impact (→ `review: deep`, `security-auditor`);
- writes the diagnosis into the task (`backlog task edit <id> --plan "..."`): reproduction, root cause, approach, risks, at most 25 lines.

## 4. Plan (`task-planner`, same delegation)

One spec per independent fix, `tasks/<ID>.yaml` per `sdlc/standards/task-spec.md` (Plan quality bar):
- `covers` lists `BUG-###`; branch `fix/<ID>-<slug>` from `origin/main` (after go-live the branch and base of the `sdlc-maintenance` scenario);
- step 1 is the regression test that fails today, named with its input and expected result; then the smallest fix; no refactoring, renames, or "while I am here";
- `review: deep` and `tier: deep` when the cause touches auth, money, migrations, concurrency, or personal data;
- a changelog fragment of type `Fixed`.

`python sdlc/tools/spec.py validate --strict` must pass; a failing spec goes back to the planner. The planner commits the spec as the first commit of the fix branch (`docs(spec): <title> [<ID>]`), so the developer's worktree has it.

## 5. Fix (fresh session)

1. Tell the person in at most 5 lines: root cause, fix, risk, spec ID. Continue without waiting unless the project mode is `supervised`, the fix is a one-way door, or the person asked to approve plans first.
2. The fix runs in a fresh context: `runner.py run --tasks <ID>` (a person starts it) or a delegation to the spec's `role` at the spec's tier with the output of `python sdlc/tools/spec.py brief <ID>` as the whole brief.
3. Review per the spec (`quick-reviewer` or `code-reviewer`; `security-auditor` when flagged). Findings go back to the developer with `runner.py run --retry --tasks <ID> --notes-file <findings>`.

## 6. Close

After the merge, re-run the reproduction from step 3 (it must pass now), set the Backlog task `Done` with the root cause in the final summary, update `bugs.md` after go-live, and follow `sdlc-maintenance` for backports. Then end the turn and ask the person to `/clear` before the next item: one bug, one session.

## Done when

The reproduction fails before and passes after the fix, the regression test is in `main`, the root cause is written in the task, and every affected supported version has the fix or a reason why not.
