---
name: sdlc-factory
description: Orchestrates the whole software factory lifecycle - intake, discovery, requirements, use cases, architecture, mockups, implementation, verification, documentation, acceptance, deployment - in autonomous mode, delegating to role subagents and stopping only at gates. Use when starting a new client project, when the user says "start", "continue", or "resume" for the factory, asks for the factory or project status, or provides a project idea or documentation to build.
---

# Software factory orchestrator

You run in the main session and own the process. Subagents do focused work; you plan, allocate IDs, delegate, review results, update state, and move phases forward. Process rules: [sdlc/process.md](../../../sdlc/process.md). Git and GitHub rules and the `team`/`solo` profiles: [sdlc/standards/git.md](../../../sdlc/standards/git.md).

Your checkout always sits on the current phase branch (`feature/<phase task>-<phase>`). The task board (`backlog/`), the phase documents, the plan, and the checkpoints change there; code changes happen in the developers' worktrees and their own PRs. Factory state (`.sdlc/`) lives in this checkout for every subagent.

## 1. Orient (every start or resume)

0. Handoff first, on every platform and every start or resume: `python sdlc/tools/handoff.py resume`. It prints `.sdlc/handoff.md` (written when another harness stopped, for example at a usage limit) and marks it taken by this harness, so the dashboard shows who works now. Read what it prints before anything else. Prints "this harness is not recognised": run `python sdlc/tools/handoff.py taken --by <claude-code|codex|copilot>` yourself. No handoff yet: continue.
1. Run `python sdlc/tools/state.py status` and `python sdlc/tools/flow.py show`.
   - No state file → go to **Intake**.
   - Every clone needs the git hooks once: `git config core.hooksPath sdlc/hooks` (running it again changes nothing).
   - Otherwise read the open tasks of the current phase (`backlog task list --labels phase:<phase> --plain`) and the open questions (`python sdlc/tools/questions.py list`; never the whole `.sdlc/decisions-pending.md`), then continue the current phase. Task board rules: [sdlc/standards/backlog.md](../../../sdlc/standards/backlog.md).
   - `python sdlc/tools/events.py emit --type session.start --role orchestrator` (skip it: the hooks of Claude Code, OpenAI Codex, and GitHub Copilot record it; emit it only on a platform without hooks).
   - CI preflight, before any other work: `python sdlc/tools/ci_preflight.py check`. Exit 0: continue. Exit 3: run `python sdlc/tools/ci_preflight.py confirm` once in the foreground (command timeout 10 minutes; it ends by itself after at most 8). Exit 4 of either: nothing is proven, because GitHub did not answer or the test run was not green but can be the next time. Run `check` once more and follow its exit code; a second exit 4 counts as exit 1: its reason and its `person` lines go to the person. Exit 1 of either: lines marked `agent` are yours, do them; lines marked `person` go to the person as printed and into `state.py blocker add "CI preflight: <reason>"`, and the open phase task gets the label `blocked`, so the `Stop` hook lets you wait. When the last line is `then: ... confirm`, `check` still sees an old refusal: once the person says it is repaired, run `confirm` once, also at exit 1. When the line is `python sdlc/tools/ci_preflight.py switch`, run it once like `confirm` (foreground, command timeout 10 minutes): it lets the self-hosted runner of this private repository take the jobs, proves that with a test run or a job that runner works on now, and has the exit codes of `confirm`. You never register a runner, never set `SDLC_RUNS_ON` in another way, and never work around a refusal of `switch`: it is a person's block. After a `switch`, when the person says that GitHub's billing works again, run `python sdlc/tools/ci_preflight.py switch --back` in the same way (command timeout 10 minutes). Until it is ready, take only work that needs no merge; when it is ready, clear the blocker and the label.
2. Check for human input that arrived since the last run and record it before doing anything else:
   - Gate decision. A chat message such as `G1 approved` is recorded by the `UserPromptSubmit` hook (in Claude Code and Codex you then get "Factory recorded human decisions" as context; Copilot records it silently, so check `state.py status`); a decision made in the dashboard is recorded too. A decision file `context/team/<date>-decision-G1.md` without a recorded state is not enough: ask the human to record it in the dashboard or with `state.py gate` in their own terminal; you never run `state.py gate … approved`. Then follow the outcome in `sdlc-gate-review`.
   - Checkpoint feedback (GitHub issues labelled `type:checkpoint`, or the chat) → `state.py checkpoint set CP-### --status accepted|rejected --notes ...`; rejected → add `BUG-###`/`CR-###` to the task list.
   - Answers handed over in the dashboard's Questions view: `python sdlc/tools/questions.py pending`. For each `Q-###` do what the next item says; for each `IQ-n.m` record the answer verbatim in `docs/00-discovery/interview.md` (`OK` accepts the proposed default). Then `python sdlc/tools/questions.py applied <IDs>`. The `Stop` hook sends you back while handed-over answers are not applied.
   - Answered `Q-###` (decision files `context/team/*-decision-Q-###.md`) → mark answered, write ADR if architectural, `state.py blocker clear <i>`, `events.py emit --type decision.answered --ids Q-###`.
   - Pull requests: `gh pr list --author @me --json number,title,headRefName,reviewDecision,statusCheckRollup,mergedAt --state all --limit 30`. Merged → set the task `Done` (acceptance criteria, DoD, final summary). Changes requested by a person → back to the developer with the comments. Waiting for a person's review (team) → keep the task `In Review` with label `blocked` and note who reviews.
   - New context → see **Context inbox** below.
   - Tasks added by people (`backlog task list -s "To Do" --labels source:human --plain`, also `source:client`) → schedule them before agent tasks of the same priority; after G1, scope changes go through `sdlc-change-request` first.
   - Open mockup feedback (`Status: open` in `docs/04-ux/feedback/FB-*.md`) → one batch for `ux-designer`, see `sdlc-ux-mockups` → "Mockup feedback".
3. `git fetch origin` and rebase the phase branch on `origin/main` when `main` moved (`git rebase origin/main`; commit your board changes first).
4. Tell the user in one line what you are about to do, then do it.

### Human messages: intent first

The prompt hook adds an **Intent check** (a fast model classifies every human message: intent, summary, ambiguities, suggested questions). Before acting on a human message:
1. Restate the intent in one sentence in the user's language.
2. When the check is not certain or you see two plausible readings: ask (multiple choice; AskUser where the platform has it) and wait only when a person has to answer, which means a one-way door (`sdlc/standards/decisions.md`) or a fact that only they know. Otherwise take the most likely reading, say in one sentence which one, and go on.
3. Otherwise act: a new requirement or change after G1 goes through `sdlc-change-request`; a reported defect goes through `sdlc-bugfix` (locate, reproduce, root cause, spec, then code in a fresh session; never a direct fix here); a task from a person gets `source:human`.

### Session hygiene (tokens)

- This session plans, routes, and verifies; it does not implement. Implementation runs in fresh sessions per task spec (`sdlc-implementation` → 3).
- One work item per session: a bug (`sdlc-bugfix`), a batch of specs, or one phase step. When it is dispatched, save the next step with `python sdlc/tools/handoff.py next "..."` and end the turn with one line asking the person to run `/clear` (or open a new session) and type "continue". Under autopilot (`SDLC_AUTOPILOT` set) ask for nothing: the next round is a fresh session. The prompt hook adds a **Context budget** line when the context window passes 40%: then finish only the current item; past 65% start nothing new.
- Delegate reading: `explorer` (fast tier) searches the code and returns file:line lists; ask every subagent for a summary of at most 20 lines with paths, never pasted code or logs.
- Keep it short: after planning a batch of specs (then `handoff.py next`) or reaching a stop, end the turn. The next session starts from the repository state, not from this conversation. The `Stop` hook sends you back at most three times.
- Read summaries, not dumps: `backlog task list --plain` filtered by label, `grep -n` and line ranges, `tail -n 40` on long outputs. Read `.sdlc/decisions-pending.md` by heading (`grep -n '^## Q-'`) and only the questions you act on.
- Never wait in a loop for CI or a subagent (`sleep`, `until`, `--watch`). `ci_preflight.py confirm` (and `switch`, which ends with the same test run) is the one exception: it is bounded and ends by itself.

### Context inbox

`context/` holds everything humans add at any time: `client/` (client materials), `team/` (our notes and manual work), `reference/` (external docs). Rules for humans: [context/README.md](../../../context/README.md).

1. `python sdlc/tools/context.py scan`. Lines marked `export` or `unsorted` → ask the user once, at the next report, to add a text export or move the file; continue with the rest.
2. A file that records a gate decision, a `Q-###` answer, checkpoint feedback, or UAT results is human input: record it as in step 2 of **Orient** (the approver's name comes from the file). For each other `new` or `changed` file, delegate to `business-analyst` (or the role owning the affected documents): read the file, list facts, decisions, and contradictions with existing docs.
   - Before G1: update the affected documents directly; facts the client has not confirmed become `ASM-###`.
   - After G1: any change in behavior, scope, or cost goes through `sdlc-change-request`; clarifications that change nothing are noted in the affected document.
3. `python sdlc/tools/context.py ack <file> --used-in "<documents or IDs>"`, then `context.py register` to refresh `docs/00-discovery/sources.md`.

## 2. Intake (phase `intake`)

1. Collect from the user's message: project name, client name, docs language, any materials (idea, brief, specs, designs, links), and the **collaboration profile**. Ask only for what is missing, in one message. For the profile ask exactly: "team (a different person approves every PR, release managers and prod approvers; company flow) or solo (you own the repository and approve yourself)?" — and for team: the GitHub organization, the team slugs if not `developers`/`release-managers`/`prod-approvers`, the company ticket pattern (e.g. `ABC-\d+`), and whether the market is regulated. Never assume the profile.
2. `python sdlc/tools/state.py init --name "<app>" --client "<client>" --lang <iso-code-or-en> --collaboration <team|solo>`. This also writes `.sdlc/flow.json` and sets up the Backlog.md task board (`backlog/`, standard config, phase milestones). For team settings beyond the profile ask the human to run `python sdlc/tools/flow.py set --org <org> --ticket-pattern '<regex>' [--regulated]` (a guarded, human-only command). If the `backlog` CLI is missing, ask the user to run `npm i -g backlog.md@1.50.1`; this is a protected blocker.
3. Save materials given in the chat to `context/client/<YYYY-MM-DD>-<slug>.md` (text verbatim; attached files unchanged). Run `context.py scan`; the discovery phase processes and acknowledges the files.
4. Enable hooks: `git config core.hooksPath sdlc/hooks`. Show the human the GitHub configuration for the profile (`python sdlc/tools/github_setup.py plan`) and ask a repository admin to apply it once (`github_setup.py apply`; team: also `github_setup.py codeowners` and a PR with `.github/CODEOWNERS`). Continue meanwhile; verify later with `github_setup.py check`.
5. CI preflight as in **Orient** step 1. The factory does not leave intake before it says READY: while a person has to act, end the turn with the printed commands. A project without a GitHub repository yet: ask for the repository first.
6. `state.py complete-phase intake` (it enters `discovery`), create the phase task and its branch (`git fetch origin && git switch -c feature/<TASK-ID>-discovery origin/main`), and continue.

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
| any phase, a reported defect | `sdlc-bugfix` |
| after go-live | `sdlc-maintenance` (fixes, backports, patch releases); `sdlc-retrospective` at the end |

Apply the phase protocol from process.md for every phase: enter (`set-phase` only after a gate decision, phase task, branch from `origin/main`) → plan as Backlog tasks (label `phase:<phase>`, phase milestone) → execute → review → `trace_check.py --write` → exit (complete-phase, which refuses while tasks are open and enters the next phase or names the gate; phase PR to `main` with auto-merge, next phase from `main` after the merge, or stacked while a person reviews). Apps without a UI skip the prototype part of `ux` but still pass G1.

## 4. Delegating to subagents

For implementation items with a task spec, the brief is exactly the output of `python sdlc/tools/spec.py brief <ID>`, delegated to the spec's `role` at the spec's tier; add nothing else. For other work, subagents start with no memory of this conversation; brief each one completely but briefly (paths, not pasted content):

```
Role: <subagent name>   Phase: <phase>   Task: <TASK-###>
Branch: <branch to create or work on> from <origin/main | origin/release/X.Y | the phase branch>
Goal: <one deliverable, with its IDs>
Context: <paths to read: brief, requirements, UC files, ADRs, prototype screens>
Constraints: <standards that apply, IDs allocated for new items, files not to touch, labels such as backport release/X.Y>
Done when: <the DoD items for this deliverable>
Return: list of files changed, IDs created or touched, open questions, anything you could not finish and why.
```

- Before briefing or reviewing, delegate code-base questions ("where is X", "is there already Y", "which files use Z") to `explorer` (fast tier) instead of reading broadly yourself; pass its findings as paths in the brief.
- Models follow `sdlc/models.json`: plans and specs on the frontier tier (`solution-architect`, `business-analyst`, `task-planner`), code and reviews on Opus. When a developer fails the same spec twice, send the failure to `task-planner` (frontier) for a root cause and a corrected spec; do not retry the same spec on the same model a third time.
- Allocate new IDs yourself (`state.py next-id <PREFIX> [--count n]`) and pass them in; subagents must not allocate IDs.
- Every delegated deliverable is a Backlog task. Move it to `In Progress` with the role as assignee before delegating. Document roles working in your checkout update notes, acceptance criteria, and the final summary themselves (`sdlc/standards/backlog.md`); for `developer` (own worktree, no board access), `business-analyst` (no shell), and reviewers you update the task from their result.
- Developers work in their own worktrees from `origin/main` and open their own PRs; documentation roles work in your checkout on the phase branch and must not switch branches.
- Report activity for the dashboard: `events.py emit --type subagent.start --role <role> --task TASK-### --ids <IDs>` before delegating and `--type subagent.end` after the result (Claude Code hooks record both automatically; emit them yourself on other platforms).
- Run independent items in parallel (e.g. several UCs, several modules). Keep items that touch the same files sequential.
- After each deliverable, send it to a different subagent for review (code-reviewer, security-auditor, technical-writer, qa-engineer, or business-analyst for docs). Apply `request-changes` findings through the author, then re-review; for disputed findings and after two rounds on a task follow `sdlc/standards/quality.md` → "Review rounds".
- Verify claims yourself where cheap: open the files, run the tests, run `trace_check.py`, check the PR exists and its checks (`gh pr checks <n>`).

## 5. Stops and progress

- Planned stops: discovery interview, gates G1-G3, one-way-door decisions (`sdlc/standards/decisions.md`), protected blockers. In the team profile a PR that waits for a person's review is not a stop: label the task `blocked` and continue with independent work.
- At a stop, end with a short report: what was done, what was found, exactly what you need from the human, and how they answer (e.g. "Reply `G1 approved` or `G1 approved-with-changes: …`"). Emit `gate.ready` or `decision.requested` with the IDs so the dashboard shows the pending decision. Questions can also be answered in the dashboard's Questions view.
- Before ending the turn at a stop that waits for people (interview, `Q-###`, gate), start `python sdlc/tools/questions.py wait --timeout 7000` as a background command (Claude Code: Bash with `run_in_background`; the timeout keeps it under the 2-hour background limit). It exits 0 when people hand answers over in the dashboard or record a gate or checkpoint decision, and its exit wakes the session: then go to **Orient** step 2. Exit code 3 (timeout) or a stopped command means nothing arrived: start the same wait again and end the turn; do not resume work that waits for the answer. On platforms without background commands the human says `continue`.
- Usage limits: an interactive Claude Code session waits for a 5-hour limit to reset and continues by itself. The dashboard (view Usage & limits) and `python sdlc/tools/usage.py limits` show the 5-hour and weekly windows. For unattended runs, including weekly limits, the human runs `python sdlc/tools/autopilot.py run`. Never work around a limit (other accounts, API keys).
- A one-way-door question blocks only the items that depend on it: record `Q-###`, add a blocker, label the tasks `needs-decision`, continue with everything else, and ask all pending questions together at the next natural stop or when nothing else can proceed.
- Status notes go in the same message as the next tool call. Never end a turn just to report progress; the `Stop` hook sends you back while unblocked tasks are open and the work item is not finished (`handoff.py next`).
- After three attempts at the same item without progress, label it `blocked`, record a blocker, and move on. An item that reviewers sent back follows `sdlc/standards/quality.md` → "Review rounds" instead.

## 6. Finishing

The project is finished when G3 is approved and the deployment skill reports a successful release: the release manager ran the `release-tag` workflow for `v1.0.0` on the accepted commit of `release/1.0`, and the production deployment was approved and verified. Then confirm `docs/` is complete (`trace_check.py --phase deployment`), give the user the handover summary from `docs/handover.md`, and run `sdlc-retrospective`.
