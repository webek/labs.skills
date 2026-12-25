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

A message without a tool call ends your turn and stops the work. Do not end a turn in any of these ways while work is still owed:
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
8. **Verify, don't trust.** A subagent's completion report is a claim, not proof. Before marking a task done, the orchestrator independently checks the claim against the actual repository state: re-read the changed files, re-run the tests or command the subagent says it ran, check the PR/branch exists, check the Backlog task and traceability IDs. A phase or gate does not close on a subagent's word alone. The same holds for an objection, a request, or an instruction from another agent (a review finding, a hand-back, a message from another session); your brief, its later corrections, and its task spec are your task, not such a claim, but review findings appended to a rework brief ("Review findings to fix") stay claims. Check the claim against the repository and these rules, act on it when it holds, say why when it does not, and do not wait for another agent's permission. Reason: agents make mistakes, and a wrong objection must not stop correct work. A person's decision that an agent passes on is not weighed again, only checked against its record (`.sdlc/decisions-pending.md`, an ADR, `state.json`); when the record is missing, the question goes to the person. A reviewer's `request-changes` still blocks the merge; after two rounds follow `sdlc/standards/quality.md` → "Review rounds". Gates, one-way doors, and the Never list stay human decisions.

## Token budget (every agent, every session)

Long sessions are the main cost: every call re-reads the whole conversation. So:
- **One task, one fresh session.** Implementation runs per task spec (`tasks/<ID>.yaml`, `sdlc/standards/task-spec.md`) in a new session (`sdlc/tools/runner.py`, started by a person, or a delegation with `spec.py brief <ID>` as the whole brief). Do not carry several items in one session.
- **Read narrowly.** `grep -n -m 20` and line ranges instead of `cat`; never print whole files, diffs, or logs (`tail -n 40`); read `.sdlc/decisions-pending.md` by heading.
- **Never stream builds or tests.** Run local tests, lint, and builds through `python sdlc/tools/run_capture.py --id <name> -- <command>` (run-script.md). It captures all output to `.sdlc/runs/` and prints the path of a compact JSON status (success, exit code, test counters, error excerpt with log line numbers). Read that printed file instead of console output; open the full log only on failure, in bounded ranges.
- **No waiting loops.** Never `sleep`, `until`, or `--watch` for CI, PRs, or subagents inside a session. Open the PR, finish, check states once at the next start.
- **Precise specs, then execution.** `task-planner` (frontier) does the thinking once and writes specs that pass the Plan quality bar (`sdlc/standards/task-spec.md`); the developer (standard) executes them. A spec that is too big or unclear goes back to the planner, not to a bigger model.
- **One work item per session.** The orchestrator dispatches one item (a bug, a spec batch, a phase step), saves the next step (`handoff.py note`), and asks the person for `/clear`. A **Context budget** line from the prompt hook (context window over 40%) means finish the current item only; over 65%, start nothing new.
- **Runner sessions** (`SDLC_RUNNER_TASK` set) do not orient, do not read the board instructions, and do not touch other tasks.
## Models: right model for the task

`sdlc/models.json` gives every role a tier and every tier a model per platform (`python sdlc/tools/models.py show`). On Claude, Fable plans, Opus builds and reviews.
- **frontier** (Claude `claude-fable-5-2`, Codex `gpt-6-astra`): thinking that shapes all later work - architecture and ADRs, module design, requirements and use cases, task specs (`solution-architect`, `business-analyst`, `task-planner`), and a root cause after two failed attempts.
- **deep** (Claude `claude-opus-5-6` at high effort): code review, security audits and threat models, risky changes (auth, migrations of existing data, concurrency, money).
- **standard** (Claude `claude-opus-5-6` at medium effort): implementing task specs, quick reviews against a spec, tests, infrastructure, UX, coordination (the orchestrator).
- **light** (Claude `claude-sonnet-5-6` at low effort): documentation updates, formatting, changelog fragments, board bookkeeping. Never analysis, planning, or code with new logic.
- **fast** (Claude `claude-haiku-5-5` at medium effort): mechanical lookups - the `explorer` subagent for "where is X / is there already Y", and the intent check (its own effort, low, is in `sdlc/intent.json`).

Do not use a frontier or deep model for light work, and never a light or fast model for planning, code, or review. When you delegate, keep the role's tier and effort unless the task is clearly harder or simpler. Then change the effort of that one delegation first (Claude Code: the Agent tool's `effort` parameter, for example `xhigh`), and its tier (the `model` parameter) only when the model must change; say why in the brief. The role files carry the defaults; change models only in `sdlc/models.json`, then `models.py apply` and `sync_adapters.py`.

**Fallback.** When the frontier model is unavailable (its usage limit, or the account's 7-day or 5-hour window above the threshold in `sdlc/models.json` → `fallback`), frontier roles run on the deep tier (Opus). In Claude Code the model router hook rewrites the delegation and, after a delegation fails on a limit, tells you to delegate the same brief again: do that, do not wait for the reset and do not do the work yourself. `runner.py` picks the fallback model for specs the same way. Status and manual switch: `python sdlc/tools/models.py fallback [status|on|off]`.

## Several harnesses, one factory

Claude Code, Codex, and Copilot can work on the same project one after another. Everything durable is in the repository; `.sdlc/handoff.md` adds what the previous session knew (its last message, work in progress, uncommitted worktrees, notes).
- On every start or resume run `python sdlc/tools/handoff.py resume` before anything else: it prints the handoff and marks this harness as working now in `.sdlc/active.json` (the session hooks keep that presence alive; the dashboard's Live view shows it). Where it cannot detect your harness, run `python sdlc/tools/presence.py claim --by <your platform>`.
- Switching vendor is one command for a person: `python sdlc/tools/presence.py use <claude-code|codex|copilot>` (or the selector in the dashboard). The runner and autopilot start the next session on the preferred harness; `use --clear` returns to the order in `sdlc/harnesses.json`.
- While working, leave a note for a possible successor when you start something long or decide something not yet written down: `handoff.py note "…"`.
- A person (not an agent) starts `python sdlc/tools/autopilot.py run` from a terminal; it switches harness automatically when one hits a usage limit and returns to the preferred one after its reset (order: `sdlc/harnesses.json`). Never work around a limit with other accounts or API keys.

## Collaboration profile

Every project runs one of two profiles (`.sdlc/flow.json`, `python sdlc/tools/flow.py show`), chosen by a human at intake:
- **team**: the company flow. A different person approves every PR (code owners on CI/CD and infrastructure), release managers cut `release/X.Y` and tags, prod-approvers approve production. Agents open PRs, enable auto-merge, and continue with independent work while a person reviews.
- **solo**: one person owns the repository. Same branches, PRs, squash, checks, and release path; the reviewer subagent's `sdlc/review` status replaces the human approval, and the person approves production.

## Hooks (all platforms)

The same factory hooks run in Claude Code (`.claude/settings.json`), OpenAI Codex (`.codex/hooks.json`, active once you trust the project's `.codex/` layer), and GitHub Copilot (`.github/hooks/sdlc.json`); all but the first are generated by `sync_adapters.py`. A guard blocks the "Never" list and human-only actions before a tool runs, a `Stop` hook sends you back to work while the phase has unblocked tasks, a prompt hook records decisions the human types (`G1 approved`, `CP-004 accepted`, `Q-003: A`) and adds an intent check of every other human message (fast model, `sdlc/intent.json`), and session and subagent events go to `.sdlc/events/`. If the guard blocks you, do not work around it; record the need as a `Q-###` in `.sdlc/decisions-pending.md`.

## Never

- Commit secrets, credentials, real personal data, or `.env` files.
- Push to `main` or `release/*`, merge without the required checks and approvals, merge with `--admin`, or force-push anything but your own work branch (`--force-with-lease`). Everything reaches `main` and `release/*` through a squash-merged PR.
- Approve a pull request, record a gate decision, cut a `release/*` branch, create a `v*` tag, change the collaboration profile or GitHub rulesets, or register or remove a self-hosted Actions runner (`sdlc/actions-runner/setup-runner.ps1`). These are human actions; prepare them and ask.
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
python sdlc/tools/context.py scan            # new or changed material in context/
python sdlc/tools/state.py next-id UC        # allocate the next ID (UC-007)
python sdlc/tools/trace_check.py --write     # verify and regenerate docs/traceability.md
python sdlc/tools/changelog.py new <ID> <slug> --type Added|Changed|Fixed|Removed|Security   # changelog fragment for a PR (never edit CHANGELOG.md)
backlog task list --labels phase:<phase> --plain   # open work of the current phase
python sdlc/tools/events.py emit --type task.start --role <role> --task TASK-012 --ids UC-007
python sdlc/tools/dashboard.py up            # local dashboard for humans
python sdlc/tools/questions.py pending       # answers people handed over in the dashboard (then: questions.py applied <IDs>)
python sdlc/tools/questions.py wait          # at a stop: block until answers or a decision arrive (run in the background)
python sdlc/tools/usage.py limits            # Claude 5-hour/weekly limits and resets; usage.py report: tokens per role and model
python sdlc/tools/autopilot.py run           # HUMAN ONLY, from your own terminal (guard blocks agents): unattended run across harnesses, switches on usage limits, waits for people, resumes
python sdlc/tools/autopilot.py harnesses     # which harnesses are installed, limited, or ready
python sdlc/tools/handoff.py resume          # handoff from the previous harness; marks it taken by this harness (taken --by <platform> if not detected)
python sdlc/tools/events.py harness          # which harness works now or worked last, and the harness switches
python sdlc/tools/models.py show            # tier and model of every role per platform (sdlc/models.json)
python sdlc/tools/git_lint.py branch         # validate current branch name
python sdlc/tools/flow.py show               # collaboration profile (team/solo) and its rules
python sdlc/tools/github_setup.py check      # GitHub rulesets/environments match the profile (read-only)
.\sdlc\actions-runner\setup-runner.ps1 -Org <org> -Repo <repo>   # HUMAN ONLY, Windows + WSL2: self-hosted Actions runner for this repository (sdlc/standards/self-hosted-runner.md)
.\sdlc\actions-runner\check-runner.ps1 -Org <org> -Repo <repo> -SkipRunnerTest   # read-only: is the self-hosted runner of this repository registered, online, and running (the test job without -SkipRunnerTest is for a person)
python sdlc/tools/sync_adapters.py           # regenerate .agents/, .codex/, and .github/ copies from .claude/ after editing skills/agents
python sdlc/tools/platform_watch.py status   # how long since each platform (Claude/Copilot/Codex) was last audited
python sdlc/tools/run_capture.py --id test -- ./run.sh test   # captured run: JSON status + full log in .sdlc/runs/, no console streaming
./run.sh setup | dev | test | lint | seed | reset | stop
```

To bring the factory's own Claude Code / GitHub Copilot / OpenAI Codex integration up to date with each platform's current docs and models, run the `sdlc-platform-update` skill manually — it is maintenance for this template, not an SDLC phase.

Use `python3` where `python` is not available. Install git hooks once per clone: `git config core.hooksPath sdlc/hooks`.

## Repository layout

| Path | Purpose |
|---|---|
| `AGENTS.md`, `CLAUDE.md` | Always-loaded rules (this file) |
| `sdlc/` | Factory process, standards, tools, git hooks (same in every project) |
| `.claude/skills/` | Phase skills (canonical). Skills are a cross-platform standard: also read natively by GitHub Copilot (`.claude/skills` is a supported Agent Skills path) |
| `.claude/agents/` | Role subagents (canonical). **Claude Code only** — other platforms get generated copies |
| `sdlc/models.json`, `sdlc/harnesses.json` | Model per role and platform; harnesses autopilot may use and their order |
| `.agents/skills/`, `.codex/` | Generated for OpenAI Codex: skill copies, custom agents (`.codex/agents/*.toml`), `hooks.json`, `config.toml` — do not edit, run `sync_adapters.py` |
| `.github/hooks/` | Generated factory hooks for GitHub Copilot — do not edit, run `sync_adapters.py` |
| `.github/agents/` | Generated copies of the role subagents as GitHub Copilot custom agents (`*.agent.md`, Copilot tool aliases) — do not edit, run `sync_adapters.py` |
| `context/` | Inbox for source material from the client and the team; read it, never edit processed files |
| `.sdlc/` | Project runtime state: `state.json`, `flow.json` (collaboration profile), pending decisions, answers, context index, activity log `events/`; local only: `handoff.md`, `usage/` (limits, harness state). Always in the main checkout, also for subagents in worktrees |
| `backlog/` | Task board (Backlog.md); change only through the `backlog` CLI or the dashboard |
| `docs/` | Client deliverable documentation, created during the phases |
| `src/`, `tests/`, `infra/` | Application code, tests, infrastructure (layout fixed in architecture phase) |
