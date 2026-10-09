# Task board (Backlog.md) and activity log

Every planned piece of work is a Backlog.md task in `backlog/tasks/`. Humans add work through the CLI, `backlog browser`, or the factory dashboard; agents use the CLI. Reason: one Markdown task board in git, readable by people, agents, and the dashboard.

## Setup (once per project, done by `state.py init`)

`python sdlc/tools/backlog_setup.py setup --name "<app>"` runs `backlog init` (CLI instructions in `AGENTS.md`), writes the standard config, and creates one milestone per phase. `backlog_setup.py check` verifies the config; CI runs it. Install the CLI with `npm i -g backlog.md`.

Standard config (`backlog/config.yml`, print it with `backlog_setup.py config`):

| Setting | Value | Reason |
|---|---|---|
| `statuses` | To Do, In Progress, In Review, Done | In Review = PR open, waiting for a different role |
| `priorities` | Critical, High, Medium, Low | Critical only for blockers of a gate or production |
| `types` | feature, bug, change-request, feedback, docs, test, infra, security, spike, chore | maps to commit types and ID prefixes |
| `labels` | `phase:<phase>`, `role:<role>`, `source:agent/human/client`, `blocked`, `needs-decision`, `checkpoint` | board filters per phase, role, and origin |
| `definition_of_done` | 8 items (tests, lint, trace check, docs, review, git standard, summary) | added to every new task |
| `auto_commit` | false | commits must follow `sdlc/standards/git.md` |
| `check_active_branches` | true, 30 days | task status stays correct across feature branches |
| `remote_operations` | true when the repo has a remote | includes pushed branches of other agents |
| `zero_padded_ids`, `task_prefix` | 3, `task` | IDs `TASK-001` |
| milestones | `01 discovery` … `10 deployment + G3` | progress per phase |

Change the standard only in `sdlc/tools/backlog_setup.py`, then run `setup` again.

## Task anatomy

```bash
backlog task create "Implement UC-007 export to CSV" \
  -d "Covers: UC-007, REQ-012" --type feature --priority high \
  -l phase:implementation,role:developer,source:agent -m "06 implementation" \
  --ac "Gherkin scenarios of UC-007 pass" --ac "Export of 10k rows under 3 s (NFR-004)" \
  --doc docs/02-use-cases/UC-007-export-csv.md --dep TASK-012
```

- **Title**: imperative, starts with the factory ID it serves (`UC-007`, `CR-003`, `BUG-011`, `FB-004`, `ADR-0005`) when there is one.
- **Description**: first line `Covers: <IDs>` (machine-read by `trace_check.py`; unknown IDs fail the check), then context: why, links, constraints.
- **Acceptance criteria**: observable and testable; one criterion per Gherkin scenario or measurable NFR target. Never "works correctly".
- **Labels**: exactly one `phase:`, one `role:` (the owner), one `source:`.
- **Milestone**: the phase milestone. **Dependencies**: `--dep` for real ordering only.
- **Documentation**: `--doc` to the spec files the agent must read; `--ref` to code paths.
- Size: one task = one agent session = one PR. Split anything larger with `-p <parent>` subtasks.

## Workflow

| Step | Command | Who |
|---|---|---|
| Plan a phase | create tasks for every deliverable with `phase:<phase>` | orchestrator |
| Pick work | `backlog task list -s "To Do" --labels phase:<phase> --plain`, highest priority, `isReady` first | orchestrator |
| Start | `backlog task edit TASK-012 -s "In Progress" -a @<role> --plan "<steps>"` | assigned role |
| Progress | `backlog task edit TASK-012 --append-notes "<finding>"` | assigned role |
| Review | `-s "In Review"` when the PR is open | assigned role |
| Finish | `--check-ac <n>`, `--check-dod <n>`, `--final-summary "<files, IDs, follow-ups>"`, `-s Done` | assigned role after approval |
| Blocked | add label `blocked`, `--append-notes "Blocked: <reason>"`; one-way door → also `needs-decision` and `Q-###` | anyone |
| Clean up | `backlog cleanup` after a phase ends | orchestrator |

- Use the CLI, never edit task files by hand (Backlog.md keeps metadata consistent).
- Before creating, executing, or finalizing tasks, read `backlog instructions task-creation | task-execution | task-finalization`.
- Tasks with `source:human` or `source:client` come from people (dashboard, browser). Take them before agent-created tasks of the same priority. After G1, a task that changes scope becomes a `CR-###` first.
- Factory IDs (`REQ`, `UC`, `ADR`, …) still come from `state.py next-id`; task IDs come from Backlog.md.
- `backlog/docs/` and `backlog/decisions/` are not used: documents live in `docs/`, decisions in ADRs and `Q-###`.

## Activity log (`.sdlc/events/`)

Agents report what they do so the dashboard can show who works on what. `state.py` records phase changes, gate decisions, and checkpoints automatically; Claude Code hooks record sessions and subagents. Everything else is reported with:

```bash
python sdlc/tools/events.py emit --type task.start --role developer --task TASK-012 --ids UC-007
python sdlc/tools/events.py emit --type task.done  --role developer --task TASK-012 --ids UC-007
```

| Type | When |
|---|---|
| `subagent.start`, `subagent.end` | before delegating and after the result (orchestrator; automatic in Claude Code) |
| `task.start`, `task.done` | task moves to In Progress or Done |
| `gate.ready`, `decision.requested` | gate package sent, `Q-###` recorded |
| `artifact.written` | a document or prototype screen is created (`--ids`, `--note <path>`) |
| `feedback.fixed` | an `FB-###` is fixed |

Set `SDLC_PLATFORM=copilot` or `factory` in the shell profile on those platforms so events show their origin.
