# Task specs and the runner

Big tasks run in long sessions that re-read the same context on every model call. Measured on a real project:
a developer subagent made a median of 181 model calls with 213k tokens of context per call, and the
orchestrator session reached 966k. The fix is many small tasks, each described precisely enough that the
developer only executes it, and each run in a **fresh headless session** with a short brief.

Who does what (`sdlc/models.json`): the `task-planner` (frontier tier, Fable) writes the specs; the developer
(standard tier, Opus) implements them; reviewers run on Opus. The plan, not the
implementer, decides how simple the code ends up, so the effort goes into the spec.

- A **task spec** is one YAML file per Backlog task: `tasks/<BACKLOG-ID>.yaml` (for example `tasks/TASK-345.yaml`),
  linked to the Backlog task by `id`. Template: [`tasks/_template.yaml`](../../tasks/_template.yaml).
- `python sdlc/tools/spec.py` creates, validates, lists, and renders specs.
- `python sdlc/tools/runner.py run` (human-only, like autopilot) starts one session per ready spec and records it.

No spec, no code: the guard blocks edits of application code on a branch unless `tasks/<ID>.yaml` exists for the branch's ticket or names the branch in `branch:` (documents, `tasks/`, `backlog/`, `changes/`, and factory files are free; runner sessions are trusted). Defects reach a spec through `sdlc-bugfix`.

## Size rules

One task = one use case (or one bug, one CR slice), at most **6 files**, about **200 changed lines**, at most
**8 steps**, one-sentence goal. Anything bigger is split into several specs linked by `depends_on`.
`spec.py validate` warns when a task looks too big; `--strict` turns these warnings into errors.

## Fields

| Field | Required | Rules |
|---|---|---|
| `id` | yes | Backlog ID (`TASK-345`); the file name is `<id>.yaml`; the Backlog task must exist |
| `title` | | short imperative title |
| `covers` | | list of UC/REQ/NFR/BR/CR/BUG IDs; warning for more than one UC |
| `role` | yes | agent file `.claude/agents/<role>.md` (without `.md`) |
| `tier` | | `frontier`, `deep`, `standard`, `light`, `fast`; default: the role's tier in `sdlc/models.json`. Code is `standard` (or `deep` for risky slices), never `light` or `fast` |
| `depends_on` | | Backlog IDs; each must be a spec or a Backlog task; no cycles; the task is ready only when all are Done |
| `branch` | yes | `feature\|fix\|hotfix\|chore/<ticket>-<slug>` (`sdlc/standards/git.md`); should contain the `id` |
| `base` | | default `main` |
| `goal` | yes | one sentence, at most 200 characters; warning when it contains " and " twice |
| `context` | | at most 6 items `{path, why, lines?}`; `lines` is `N` or `N-M`; the path must exist (or be created by `change`) |
| `change` | | at most 6 items `{path, action: create\|modify\|delete, what}`; modify/delete paths must exist |
| `contract` | | literal block (`\|`): signatures, endpoints, JSON shapes, i18n keys the change must provide |
| `steps` | | at most 8 short strings |
| `acceptance` | yes (≥ 1) | items `{run: <command>, expect: <text>}` or `{check: <text>}` |
| `out_of_scope` | | list of text |
| `limits` | | `max_changed_lines` 200, `max_files` 6, `max_turns` 40, `timeout_minutes` 30 (defaults) |
| `review` | | `none`, `quick` (default), `deep`; a warning asks for deep when the title, goal, covers, labels, or changed paths mention auth, security, secrets, tokens, migrations, payments, or personal data |
| `notes` | | free text |

Unknown fields are errors (typos do not pass silently). Paths are relative to the repository root.

## Plan quality bar

A spec is ready only when an Opus developer can implement it without asking a question or making a design
decision. The planner checks each spec against this list before handing it over:

1. **Goal and boundary**: one-sentence goal; `change` lists every file; `out_of_scope` says what this slice
   deliberately does not do.
2. **Exact contract**: class, method, and endpoint names with signatures; request and response JSON; status and
   error codes in the order the checks run; persistence (tables, columns, keys) the slice adds or relies on.
3. **Rule placement**: each business rule (BR ID) the slice touches, the one component or method that owns it,
   and the formula or decision table, written out (rounding mode, units, inclusive or exclusive bounds,
   time zone and DST handling, behaviour at the exact boundary).
4. **Test cases, not test topics**: named tests with concrete inputs and expected outputs, including the
   boundaries and the tricky cases (rounding halves, half-open intervals, DST days, simultaneous requests,
   another user's data). Each acceptance criterion of the UC maps to at least one test.
5. **Reuse and simplicity**: the existing code to reuse (paths), and a complexity budget in `notes` (for example
   "no new abstraction; methods under 30 lines"). Prefer one obvious design; name the alternative you rejected
   only when the developer might otherwise choose it.
6. **Proof**: `acceptance` commands that a fresh session can run, with what they must show.

A gap in this list is fixed in the spec, not left to the developer and not handed to a stronger model.

## YAML subset

Specs are read by `sdlc/tools/yamlish.py` (stdlib, strict; PyYAML's `safe_load` when installed): block
mappings and sequences, plain and quoted scalars, numbers, `true`/`false`, `null`/`~`, one-line flow lists
`[a, "b, c"]`, `|` and `>` blocks with `-`/`+` chomping, and `#` comments. Anchors, aliases, tags, flow
mappings, multi-line plain scalars, and several documents are errors with the line number. Quote values that
contain `: ` or start with a YAML indicator.

## Commands

```bash
python sdlc/tools/spec.py new TASK-345 --role developer --branch feature/TASK-345-health --title "Add health endpoint" --covers UC-012
python sdlc/tools/spec.py validate [TASK-345 ...] [--strict]
python sdlc/tools/spec.py list [--json]       # Backlog status, readiness and why not
python sdlc/tools/spec.py ready [--json]      # Backlog To Do, dependencies Done, valid, no running or finished run
python sdlc/tools/spec.py brief TASK-345 [--notes-file findings.md]   # the prompt for a delegation (rework: with the review findings)
python sdlc/tools/runner.py run [--parallel 2] [--harness claude,codex] [--tasks TASK-345,TASK-346] [--once] [--dry-run] [--worktrees|--no-worktrees]
python sdlc/tools/runner.py run --retry --tasks TASK-345 [--notes-file findings.md]   # rework of a task that already ran
python sdlc/tools/runner.py status [--json]
python sdlc/tools/runner.py logs <run_id|task> [--follow]
python sdlc/tools/runner.py clean
```

## The brief

`spec.py brief` renders: the role file body without its front matter (only the first section when the body is
longer than 2 KB), the spec fields in a compact form, and fixed execution rules: work only on this task;
read only the listed files by line range; never cat whole large files or print whole diffs; cut long output;
do not poll CI or sleep in loops; enable auto-merge only when `github_setup.py check` passes; emit
`task.start`/`task.done`; stop and report `blocked` when the spec is wrong instead of widening the scope; end
with one JSON line `{"task", "status": "done|blocked|failed", "pr", "branch", "notes"}`. A typical brief is
4-5 KB. The agent does all git work (switch to the spec's branch if it exists, else create it from
`origin/<base>`; commits, push, PR) and never runs the backlog CLI or edits `backlog/`. `--notes-file` appends a
`## Review findings to fix` section (cut at 6000 characters) for a rework session. Runner briefs add a note that
the session is headless (`SDLC_RUNNER_TASK` set: it runs one task, not the whole factory, and nobody answers).

## The runner

- **Harness**: `--harness`, else the preferred harness (`presence.py use <harness>`), else the first available
  one in `sdlc/harnesses.json` (limited, missing, or disabled ones are skipped, as in autopilot).
- **Model**: the spec's tier on that harness's model family (`task_models`, else `models`; `sdlc/models.json`).
- **Command**: the harness's `task_command` (fallback `command`) with `{prompt}`, `{model}`, `{effort}`,
  `{max_turns}`; an empty placeholder drops its flag; bypass flags are refused. Without a native turn limit
  the runner stops a session after `max_turns` model calls.
- **Isolation**: with `--worktrees` (default when `--parallel` > 1) each task runs in a detached worktree at
  `origin/<base>` in `../.sdlc-wt/<repo>/<ID>` (`SDLC_WORKTREES` overrides the folder); a retry reuses it.
  `runner.py clean` removes only clean worktrees of finished runs and never ones with uncommitted changes.
- **Queue**: `run` keeps one queue for the whole invocation. It reads the ready specs at the start, again when a
  run ends, and every 30 s, so tasks whose dependencies become Done are picked up. `--once` runs what is ready at
  the start (all of it, as slots free) and stops. A spec with a finished run (status `ok`, or an agent result
  `done`/`blocked`) is not started again; `--retry --tasks <ID>` runs it regardless of the run records and the
  Backlog status, and `--notes-file` adds the review findings to its brief.
- **Board**: the runner sets the task `In Progress` in the main checkout before its session starts and back to
  `To Do` after a usage limit (skipped without the backlog CLI or `backlog/config.yml`; the run records still keep
  a finished task from starting again). The orchestrator moves it to `In Review`/`Done` after reading the run
  record or the PR.
- **Environment**: `SDLC_PLATFORM`, `SDLC_RUNNER_TASK=<ID>`, `SDLC_RUN_ID`, `SDLC_INTENT=off`, plus the harness's `env`.
- **Records**: `.sdlc/runs/<ID>-<UTC yyyymmddTHHMMSS>.json` with `id, task, title, role, harness, model, tier,
  status (running|ok|error|limit|timeout|killed), start, end, pid, cwd, exit, tokens {input, output, cache_read,
  cache_write}, cost_usd, calls, last_message, log`, and `result` (the agent's final JSON line) when present;
  updated every 10 s. Raw output goes line by line to `.sdlc/runs/<run_id>.log`.
- **Timeout** (`limits.timeout_minutes`) kills the process tree (status `timeout`). A **usage limit** (detected
  only in the harness's error events and non-JSON output, never in the agent's messages) marks the harness
  limited (shared with autopilot), re-queues the task, and continues with another harness or sleeps until the
  reset (`--once` stops instead). For Codex the error that ended the turn decides (`turn.failed`): a request
  that Codex tried again and got through (`turn.completed` follows) neither fails the run nor counts as a limit.
- **Events**: `run.start`/`run.end` with the task, covered IDs, harness, model, status, and tokens; the run
  claims and releases a presence session (`source: runner`).
- Beyond In Progress/To Do the runner does not change the Backlog: an `ok` run whose agent reported `blocked`
  or `failed` keeps that in `result` for the orchestrator to triage.
