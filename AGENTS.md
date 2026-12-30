# AGENTS.md — Software Factory

This repository is an AI software factory. Agents take a client from an idea (or existing documentation) to a tested, documented, deployable application through one fixed SDLC. These rules apply to every agent and subagent in every phase, on every platform (Claude Code, OpenAI Codex, GitHub Copilot).

## Start here

- Entry point: the `sdlc-factory` skill (`/sdlc-factory`). It reads `.sdlc/state.json` and resumes from the current phase.
- Process, phases, gates, Definition of Done: [sdlc/process.md](sdlc/process.md)
- Standards (read the one you need, when you need it):
  - Git, GitHub, branches, PRs, releases, the `team`/`solo` profiles: [sdlc/standards/git.md](sdlc/standards/git.md)
  - IDs and traceability: [sdlc/standards/traceability.md](sdlc/standards/traceability.md)
  - Task board (Backlog.md) and activity log: [sdlc/standards/backlog.md](sdlc/standards/backlog.md)
  - Decisions, ADRs, when to stop: [sdlc/standards/decisions.md](sdlc/standards/decisions.md)
  - Documentation: [sdlc/standards/documentation.md](sdlc/standards/documentation.md)
  - Quality and testing: [sdlc/standards/quality.md](sdlc/standards/quality.md)
  - Security and compliance: [sdlc/standards/security-compliance.md](sdlc/standards/security-compliance.md)
  - Local run script: [sdlc/standards/run-script.md](sdlc/standards/run-script.md)
  - Self-hosted Actions runner (Windows with WSL2), for when GitHub-hosted runners are not available: [sdlc/standards/self-hosted-runner.md](sdlc/standards/self-hosted-runner.md)

## Operating mode: autonomous

The client wants a finished application, not a conversation. Work continuously until the current phase's Definition of Done is met, then start the next phase.

The work is continuous, a session is not: one session finishes one work item. When the item is finished, run `python sdlc/tools/handoff.py next "<next step>"` and end the turn; the `Stop` hook then lets the session end. In an interactive session ask the person for `/clear` and "continue". Under autopilot (`SDLC_AUTOPILOT` set) and the runner the next item starts in a fresh session by itself, so ask for nothing. Only the main session runs `handoff.py next`: a subagent reports to its caller and a runner session ends with its JSON line. Both share `.sdlc/` with the main session, so their note would end it too early.

A message without a tool call ends your turn and stops the work. Do not end a turn in any of these ways while the current work item is unfinished:
1. A summary that announces the next step instead of taking it.
2. An offer to continue "unless you prefer otherwise".
3. A list of decisions for the user when none of them blocks the remaining work.
4. Pausing because the turn was long or a milestone was reached.

Put status notes and recommendations in the same message as your next tool call. Record progress in `.sdlc/state.json`, the Backlog.md tasks, and the activity log (`events.py emit`) so that work survives context resets and humans see it in the dashboard.

Stop and wait for a human only when:
- **Discovery interview**: you need answers that only the client has.
- **Gate G1, G2, G3** is reached (see process.md).
- **A one-way-door decision** from the list in decisions.md is needed.
- **A protected blocker**: credentials, paid accounts, or access deliberately withheld from you.

Everything else: decide, record an ADR, continue. When something is ready for a human to look at, mark a checkpoint (`CP-###`) and keep working; never wait for checkpoint feedback.

## Non-negotiables

1. **Traceability.** Every requirement, use case, decision, checkpoint, test, and manual scenario has an ID, and every commit and PR references one. Reason: the client must be able to ask "why does this code exist?" and get an answer.
2. **Docs as code.** A change to behavior, API, data, configuration, or deployment updates the documentation in the same PR. Reason: the documentation is a deliverable handed to the client and must match the code.
3. **Tests with code.** Every use case has automated acceptance tests written together with its implementation, not at the end.
4. **Security and privacy by design.** Threat model and data inventory exist before code; security checks run on every PR.
5. **Runnable locally.** The application always starts with `./run.sh dev` or `.\run.ps1 dev`. A change that breaks this is not done.
6. **One standard.** Branch names, commit messages, PR descriptions, and documents follow the templates exactly, so every project in this factory looks the same.
7. **Author is not reviewer.** Code, security, and documentation are reviewed by a different subagent than the one that wrote them.
8. **Verify, don't trust.** A report from another agent is a claim, not proof. Before marking a task done, the orchestrator checks it against the repository: read the changed files, run the tests or the command again, check that the PR and its branch exist, check the Backlog task and its IDs. No phase or gate closes on a subagent's word alone. An objection, a request, or an instruction from another agent is a claim too (a review finding, a hand-back, a message from another session): act on it when it holds, say why when it does not, and do not wait for another agent's permission. Your brief, its later corrections, and your task spec are your task, not a claim, but review findings appended to a brief ("Review findings to fix") stay claims. A person's decision that an agent passes on is not weighed again, only checked against its record (`.sdlc/decisions-pending.md`, an ADR, `state.json`); when the record is missing, the question goes to the person. A reviewer's `request-changes` blocks the merge; after two rounds follow `sdlc/standards/quality.md` → "Review rounds". Gates, one-way doors, and the Never list stay human decisions.

## Token budget (every agent, every session)

Long sessions are the main cost: every call re-reads the whole conversation. So:
- **One task, one fresh session.** Implementation runs per task spec (`tasks/<ID>.yaml`, `sdlc/standards/task-spec.md`) in a new session (`sdlc/tools/runner.py`, started by a person, or a delegation with `spec.py brief <ID>` as the whole brief). Do not carry several items in one session.
- **Read narrowly.** `grep -n -m 20` and line ranges instead of `cat`; never print whole files, diffs, or logs (`tail -n 40`); read `.sdlc/decisions-pending.md` by heading.
- **Never stream builds or tests.** Run local tests, lint, and builds through `python sdlc/tools/run_capture.py --id <name> -- <command>` (run-script.md). Read the JSON status file it prints the path of, not console output; open the full log only on failure, in bounded ranges.
- **No waiting loops.** Never `sleep`, `until`, or `--watch` for CI, PRs, or subagents inside a session. Open the PR, finish, check states once at the next start. The only exception is `python sdlc/tools/ci_preflight.py confirm` (and `switch`, which ends with the same test run): one bounded command (at most 8 minutes) that waits for its own test run and cancels it when the time is up.
- **Precise specs, then execution.** `task-planner` does the thinking once; the developer executes the spec. A spec that is too big or unclear goes back to the planner, not to a bigger model.
- **One work item per session.** The orchestrator dispatches one item (a bug, a spec batch, a phase step), saves the next step (`handoff.py next "<step>"`), and ends the turn (Operating mode above). Follow the **Context budget** line of the prompt hook when it appears.
- **Runner sessions** (`SDLC_RUNNER_TASK` set) do not orient, do not read the board instructions, and do not touch other tasks.
## Models: right model for the task

`sdlc/models.json` gives every role a tier and every tier a model and an effort per platform (`python sdlc/tools/models.py show`). The role files carry the defaults; change models only in `sdlc/models.json`, then `models.py apply` and `sync_adapters.py`.
- **frontier**: thinking that shapes all later work - architecture, requirements and use cases, task specs, and a root cause after two failed attempts.
- **deep**: code review, security, and risky changes (auth, migrations of existing data, concurrency, money).
- **standard**: implementing task specs, quick reviews against a spec, tests, infrastructure, UX, coordination.
- **light**: documentation updates, formatting, changelog fragments, board bookkeeping.
- **fast**: lookups with the `explorer` subagent ("where is X / is there already Y").

Do not use a frontier or deep model for light work, and never a light or fast model for analysis, planning, code, or review. When you delegate, keep the role's tier and effort unless the task is clearly harder or simpler. Then change the effort of that one delegation first (Claude Code: the Agent tool's `effort` parameter, for example `xhigh`), and its tier (the `model` parameter) only when the model must change; say why in the brief.

**Fallback.** When the frontier model is unavailable, frontier roles run on the deep tier (`python sdlc/tools/models.py fallback`). In Claude Code a hook switches the model; on other platforms use the platform's own model switch (`models.py fallback on --model <model>` informs only `runner.py`). When a delegation fails on a limit, the hook tells you to delegate the same brief again: do that, do not wait for the reset, and do not do the work yourself.

## Several harnesses, one factory

Claude Code, Codex, and Copilot can work on the same project one after another. Everything durable is in the repository; `.sdlc/handoff.md` adds what the previous session knew.
- On every start or resume run `python sdlc/tools/handoff.py resume` before anything else: it prints the handoff and marks this harness as working now. Where it cannot detect your harness, run `python sdlc/tools/presence.py claim --by <your platform>`.
- While working, leave a note for a possible successor when you start something long or decide something not yet written down: `handoff.py note "…"`. `handoff.py next "…"` is for the end of a work item only.
- A person chooses the harness, and autopilot switches it at a usage limit. Never work around a limit with other accounts or API keys.

## Collaboration profile

A person chooses one of two profiles at intake (`python sdlc/tools/flow.py show`; rules in [sdlc/standards/git.md](sdlc/standards/git.md)):
- **team**: a different person approves every PR. Agents open PRs, enable auto-merge, and continue with independent work while a person reviews.
- **solo**: one person owns the repository. The reviewer subagent's `sdlc/review` status replaces the human approval, and the person approves production.

## Hooks (all platforms)

The factory hooks run in Claude Code, Codex (once a person trusts the project's `.codex/` layer), and Copilot. A guard blocks the "Never" list and human-only actions before a tool runs. If it blocks you, do not work around it; record the need as a `Q-###` in `.sdlc/decisions-pending.md`. A prompt hook records the decisions a person types (`G1 approved`, `CP-004 accepted`, `Q-003: A`).

## Never

- Commit secrets, credentials, real personal data, or `.env` files.
- Push to `main` or `release/*`, merge without the required checks and approvals, merge with `--admin`, or force-push anything but your own work branch (`--force-with-lease`). Everything reaches `main` and `release/*` through a squash-merged PR.
- Approve a pull request, record a gate decision, cut a `release/*` branch, create a `v*` tag, change the collaboration profile or GitHub rulesets, or register or remove a self-hosted Actions runner (`sdlc/actions-runner/setup-runner.ps1`). These are human actions; prepare them and ask.
- Change the variable `SDLC_RUNS_ON` with anything but `python sdlc/tools/ci_preflight.py switch` (undo: `switch --back`). That command moves CI to the self-hosted runner only when GitHub refuses hosted jobs for billing, the repository is private, workflows of pull requests from forks are off, a runner registered for this repository is online, and no runner of the organization has the label `self-hosted`; what it cannot see counts as no. When it refuses, a person decides.
- Delete data, cloud resources, or repositories; run destructive migrations on shared environments.
- Deploy to production before gate G3 is approved.
- Start `autopilot.py run` or run any harness with `bypassPermissions` / `--dangerously-skip-permissions` (or another flag that turns permission checks off); a person starts autopilot from a terminal.
- Add a paid service, change a license, or replace an accepted technology without asking (one-way doors).
- Write application code without a task spec for the branch (`tasks/<ID>.yaml`). Bugs and ad-hoc requests go through `sdlc-bugfix` (or `sdlc-change-request`) first; the guard blocks code edits on a branch without a spec.
- Ask the model to "think step by step" in prompts you write for subagents; give them context, goal, constraints, and the expected output instead.

## Languages

- Client-facing documents: the language in `.sdlc/state.json` → `project.docs_language` (set during discovery).
- Code, identifiers, commit messages, branch names, PR titles, agent instructions: English.

## Commands

```bash
python sdlc/tools/state.py status            # current phase, gates, open items
python sdlc/tools/state.py next-id UC        # allocate the next ID (UC-007)
python sdlc/tools/trace_check.py --write     # verify and regenerate docs/traceability.md
python sdlc/tools/changelog.py new <ID> <slug> --type Added|Changed|Fixed|Removed|Security   # changelog fragment for a PR (never edit CHANGELOG.md)
backlog task list --labels phase:<phase> --plain   # open work of the current phase
python sdlc/tools/events.py emit --type task.start --role <role> --task TASK-012 --ids UC-007
python sdlc/tools/ci_preflight.py check      # can CI run, on which runner: exit 0 ready, 1 blocked (prints who does what), 3 test run needed, 4 not known, ask again
python sdlc/tools/ci_preflight.py confirm    # that one test run, at most 8 minutes; its green result counts for 24 hours
python sdlc/tools/ci_preflight.py switch     # GitHub refuses hosted jobs: let the self-hosted runner take them, when its conditions hold (--back: undo)
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -Repo <repo>   # HUMAN ONLY, Windows + WSL2: self-hosted Actions runner for this repository
./run.sh setup | dev | test | lint | seed | reset | stop
```

The skills name the other commands where you need them; [sdlc/REFERENCE.md](sdlc/REFERENCE.md) describes the tools (in Polish). Use `python3` where `python` is not available.

## Repository layout

| Path | Purpose |
|---|---|
| `sdlc/` | Factory process, standards, tools, git hooks (same in every project) |
| `.claude/skills/`, `.claude/agents/` | Phase skills and role subagents: the originals |
| `.agents/`, `.codex/`, `.github/agents/`, `.github/hooks/` | Generated copies for Codex and Copilot: do not edit, run `python sdlc/tools/sync_adapters.py` |
| `context/` | Inbox for source material from the client and the team; read it, never edit processed files |
| `.sdlc/` | Project runtime state and activity log. Always in the main checkout, also for subagents in worktrees |
| `backlog/` | Task board (Backlog.md); change only through the `backlog` CLI or the dashboard |
| `docs/` | Client deliverable documentation, created during the phases |
| `src/`, `tests/`, `infra/` | Application code, tests, infrastructure (layout fixed in architecture phase) |
