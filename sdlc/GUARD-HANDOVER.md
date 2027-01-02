# Taking the template's guard into a project

For a project that was created from this template and whose guard then grew on its own. Only a person does this:
the guard blocks agents from changing its own files, the hook launchers, and the hook settings.

Measured (TASK-412..417, TASK-486) for the project guard `sdlc/tools/guard_command.py` blob `40e91b2` with its
tests `sdlc/tools/tests/test_tools.py` blob `a649b32`, against the template guard after TASK-416, blob `24cbe0b`.
The guard after TASK-487 (blob `561e151`) and after TASK-490 (blob `adcab1d`) answers every one of these
decisions as blob `24cbe0b` does: the case files of TASK-412 to TASK-486 pass on both without a change.

If the project's files are other blobs, it moved on after this was measured. See what is new, in the project:

    git diff 40e91b2 HEAD:sdlc/tools/guard_command.py
    git diff a649b32 HEAD:sdlc/tools/tests/test_tools.py

Of the second, every part that adds or changes a test of the guard counts. The `@@` line of a part is only a
hint: it names the last class that starts above the part, not the class that changed. A new row in the first
lines of `GuardTests` stands under the name of the class before it, and a new class with guard tests under the
name of the class it follows, so read the changed lines themselves.

Before anything is copied, the decisions that those newer guard tests assert go into a new case file in the
template, `sdlc/tools/tests/guard_cases/<task>-project-guard.json` (format in `test_guard_cases.py`), named with
its count in `PROJECT_ROWS` of `test_guard_merge.py`, which fails for a file of that ending it does not name.
`test_guard_cases.py` asks the template's guard each of them. A changed project guard can also hold a rule that
the template lacks: its new tests show it as a decision the template answers differently.

## What the merge proved

The project's guard tests assert 1253 decisions that can be asked of any guard (a command, a tool call, or a
file, and the answer allow or refuse). All of them are in `sdlc/tools/tests/guard_cases/`, each with the
template's answer, and `test_guard_cases.py` checks every one:

| Decisions | Count | Where |
|---|---|---|
| Same answer before the merge | 921 | `TASK-417-project-guard.json` |
| The project's tests expect a refusal, the template allowed before the merge, refuses now | 232 | `TASK-412.json` (77), `TASK-413.json` (74), `TASK-414.json` (43), `TASK-415.json` (19), `TASK-416.json` (19) |
| The template refuses, the project expected allow | 65 | `TASK-417-project-guard.json`, groups with `"project": "allow"` |
| The template allows, the project expected refuse | 11 | `TASK-417-project-guard.json`, groups with `"project": "refuse"` |
| Added by the project's tests since (blob `7699a38` to `a649b32`), the template answers as they expect | 24 | `TASK-486-project-guard.json` |

The 38 decisions of `TASK-415.json` and `TASK-416.json` are refused by neither guard before the merge: the
project's tests name them as open gaps (an expected failure) or as a rule designed but not applied (its TA-499).
For the project they are new protection, not protection it would lose.

The 24 belong to that rule too, shell writes to tool-only files, which the project guard blob `40e91b2` still does
not apply. They are 21 rows of its test `test_shell_writes_to_tool_only_files` and the three commands of its new
test `test_shell_write_checks_stay_within_the_deadline`:
- One of the 21 needs an 8.3 file name. The project asks it only on Windows, on a volume that keeps such names,
  with the short name it reads there (`GUARD_~1.PY` for the guard file). The template refuses a write to that name
  as it is written, on every system, so the row is recorded like the others.
- The deadline test makes 13 assertions. Its three commands are recorded: a write target of 300 folders is refused
  without a lookup, 300 times `./` before a guard file hide nothing, and 200 folders are allowed. The other ten
  call the project's reader directly and time it, so they are not carried over. The template has had the same
  two limits since TASK-416 (`MAX_PARTS`, and 200 characters read per `open(`): asked of its `tool_only` and
  `python_writes`, the test's four large inputs get the same answers (three allowed, a path of 40,000 folders
  refused), each in under 0.3 s where the project's test allows 2 s.

The counts are answers of guard functions, asked as the project's tests ask: `check_command` for 764 of the 997
decisions in `TASK-417-project-guard.json` and for all 24 of `TASK-486-project-guard.json`, `evaluate` with a tool
call or a file for the other 233. The hook can answer a Bash command differently: it first takes message text in
single quotes or in a quoted heredoc out of a command that only sends it, such as `git commit` or `gh pr`. Asked
as Bash tool calls, the template allows 14 of the 65, and 5 of the 921 that the project's hook refuses. All 19 hold
only such message text. The 24 get the same answers as Bash tool calls.

## Decisions that differ, and why they stay

The template refuses, the project allowed (65):
- 63: text in double quotes, in a heredoc inside `$(...)`, or piped text that names a refused command (a commit
  message, a pull request body, a `--grep` pattern). The template takes message text out only where no shell
  expands it: single quotes on one line, or a heredoc with a quoted tag (owner decision Q-010). Agents pass such
  text in single quotes, in a quoted heredoc, or in a file (`git commit -F`, `gh pr create --body-file`).
- 2: a scratch copy of a guard file made with `cp` or a redirect (`.sdlc/runs/.../guard_command.py`). The template
  refuses a write to a file named like a guard or hook file anywhere. Make such copies with
  `git checkout-index -a --prefix=<folder>/`.

The template allows, the project expected refuse (11):
- 5: a single-quoted commit message that names a refused command, sent through a tool other than Bash
  (PowerShell, Execute, shell, an unknown tool). The template takes single-quoted message text out for every tool
  (Q-010).
- 1: `git push --force-with-lease -u origin <own work branch> 2>&1`. The project's guard read the redirect as a
  refspec (its TA-638); the template allows the push since TASK-364.
- 5: commands the project's own test marks as expected failures, so neither guard refuses them: a push behind
  `ssh` or `docker exec` (wrappers the guard does not read), a here-string into a shell (`bash /dev/stdin <<<'...'`,
  `. /dev/stdin <<<'...'`; TASK-368), and command text made at run time (`c=$(cat <<'EOF' ... ); bash -c "$c"`).

Not carried over (112 of the 1365 assertions of the project's guard tests, counted on Windows on a volume that
keeps 8.3 names; 102 of 1331 before its tests became blob `a649b32`):
- 11 decisions on inputs of its size cap, deadline, and work budget. The template bounds the time instead: a
  watchdog refuses a command whose check takes longer than `BUDGET_SECONDS` (5 s);
- 30 decisions on fixtures for the spec gate and the tool-owned files, where the template has its own tests of
  the same name;
- 68 assertions that are no decision on a command (helpers of the project's reader, payload and wrapper
  handling, timing; ten of them in its deadline test), and 3 that repeat a decision of the same test.

## What changes for agents in the project

- `sdlc/tools/sync_adapters.py` and `sdlc/harnesses.json` become files that only people change (TASK-416).
- A shell command that writes a tool-only file is refused (redirect, copy, `tee`, `sed -i`, Python write code).
- `gh workflow run` and a workflow dispatch through `gh api` are refused for every workflow whose name, file, or
  input holds `deploy`, `release`, `publish`, `rollback`, or `prod`, and for a workflow given by number. No list
  of project workflow names is kept: `deploy-vps.yml` and "Deploy to VPS" are refused by the word `deploy`.
- Text in double quotes that names a refused command is refused (see above).

## Decide first: Factory Droid

The template gave up Factory Droid (TASK-423, TASK-426): it has no `.factory/` and no `sdlc/tools/hook.py`, and
its `sync_adapters.py` neither writes nor checks `.factory/`. The measured project has both, and its
`.factory/hooks.json` starts the guard through `hook.py`. A person chooses one path before anything is copied:

- **A, give up Droid** (recommended, as the template did). Removed, in this order:
  1. the use: every Droid session in the project is closed and none is started again, in any clone. After the
     merge Droid finds no hooks there and would run without the guard;
  2. `factory` from `order` and the entry `factory` under `harnesses` in `sdlc/harnesses.json`, so that autopilot
     and `runner.py` never start Droid;
  3. `.factory/` and `sdlc/tools/hook.py`, together (`git rm -r .factory sdlc/tools/hook.py`);
  4. the tests that read them (table below). Other mentions of Droid in the project's tools and texts start
     nothing and can wait for a later update.
- **B, keep Droid.** The project keeps `.factory/`, `hook.py`, the `factory` entry, and its own
  `sync_adapters.py`, and takes only the new hook commands into that file (table below). `.factory/hooks.json`
  stays byte for byte, so Droid keeps a guard at every moment: `hook.py` starts the template's guard, which still
  reads Droid's tool calls. The price: the project merges later changes of the template's `sync_adapters.py` by
  hand, and `hook.py`, which starts the guard without `-P`, is the project's alone to keep and test.

## What to take

| File | Take | Note |
|---|---|---|
| `sdlc/tools/guard_command.py` | the whole file | the project's reader (its own `lex`, `masked_mentions`, `baseline_check`) goes; the template's readings replace it |
| `sdlc/tools/hook.sh`, `hook.ps1` | the whole files | the template's are newer: Python 3.11+ started with `-P`, a refusal also on stdout for GitHub Copilot, the payload read as UTF-8 in PowerShell |
| `sdlc/tools/hook.py`, `.factory/`, `sdlc/harnesses.json` | nothing | the template has no `hook.py` and no `.factory/`. A: removed or edited as decided above. B: the project's stay as they are |
| `.claude/settings.json` | the whole file | only the 12 hook commands differ: each runs in sh and in PowerShell and names its source (`SDLC_HOOK_SOURCE`, which the project's `events.py` does not read yet) |
| `sdlc/tools/sync_adapters.py` | A: the whole file. B: the lines `HOOK_CALL` and `CLAUDE_PS_ROOT`, the functions `claude_hook_command` and `copilot_hook_command`, and in `hook_files` the check of the `settings.json` commands, the Copilot values `powershell` and `env`, and the Codex command | the new hook commands; the file checks that `settings.json` holds exactly these. The project's file also generates `.factory/` (skills, droids, hooks) and removes stale files there, which the template's no longer does: on path B all of that stays |
| `.claude/agents/code-reviewer.md` | only the `command:` line of its hook (line 14) | the rest of the file is the project's |
| `.claude/agents/security-auditor.md` | only the `command:` line of its hook (line 13) | the rest of the file is the project's |
| `sdlc/REFERENCE.md` | the chapter `Hooki i guard` from its heading up to the heading `### Hook Stop` | replaces the project's description of its own reader. B: keep the project's row `Factory Droid` in the table of hook files and its words on `hook.py` below that table |
| `sdlc/standards/git.md` | the bullet that starts with "Message text on the command line goes where no shell expands it" | the project keeps its paragraph "Scenario 5 in detail" |
| `sdlc/tools/spec.py` | in `RULES`, rule 3: the sentence in brackets about passing a message in single quotes or with `-F` | everything else in the project's file stays (its checkout root, its slug rule, its turn budget) |
| `sdlc/tools/tests/test_guard_cases.py`, `test_guard_merge.py`, `guard_cases/` | whole | the decisions as data |
| `sdlc/tools/tests/test_guard_prompt.py`, `test_guard_gh.py`, `test_guard_powershell.py` | whole | the rules that keep agents from recording a person's decision (TASK-467, TASK-480), the reading of `gh api` (TASK-482), and the reading of PowerShell statements (TASK-487); the pattern of step 5 runs them too |
| `sdlc/tools/tests/test_tools.py` | the class `GuardTests`; A: also the class `SyncAdaptersTests` | each replaces the project's class of that name; keep the project's other test classes. A: also delete `EventsTests.test_droid_hook_commands_label_their_events`, the path `.factory/skills/sdlc-factory/SKILL.md` in `HandoffTests.test_every_platform_resumes_through_handoff_resume`, the line `assertNotIn("session.start", ...)` in the new `test_claude_hook_commands_run_the_hook_in_sh_and_in_powershell` (the project's `events.py` does not read `SDLC_HOOK_SOURCE`), and in `test_runner.py` the last line of `test_shipped_task_commands` (it reads the `factory` entry). B: in `SyncAdaptersTests.test_hooks_for_factory_and_copilot` the expected Copilot `env` becomes `{"SDLC_PLATFORM": "copilot", "SDLC_HOOK_SOURCE": "github"}` |
| `.claude/skills/sdlc-platform-update/SKILL.md` | nothing | the project's text already says that people change `sync_adapters.py` and `harnesses.json` |

Not compared here: `sdlc/hooks/` (the git hooks). Compare them with `git diff --no-index` before the hand-over.

## Steps

1. In the project, on a work branch: confirm the two blobs above
   (`git rev-parse HEAD:sdlc/tools/guard_command.py`, `git rev-parse HEAD:sdlc/tools/tests/test_tools.py`).
   If one differs, stop: the two `git diff` commands at the top show what is new, and the template records the
   new decisions before anything is copied.
2. Copy the whole files from the template's `main` and make the partial edits of the table; on path A also remove
   what the decision lists, in its order. From here until step 8 is done, no Codex session and no autopilot runs
   in this checkout, on any branch. The one exception is the session of step 4, in which a person only opens
   `/hooks`.
3. Run `python sdlc/tools/sync_adapters.py`, then `python sdlc/tools/sync_adapters.py --check`: it prints
   `adapters up to date`. Only `.github/hooks/sdlc.json` and `.codex/hooks.json` change; on path B
   `git status --short .factory` prints nothing, on path A nothing writes or checks `.factory/` any more.
4. Codex skips a new or changed hook until a person has trusted it, and step 3 changed all seven commands of
   `.codex/hooks.json`, the guard's among them. Start `codex` in this checkout, open `/hooks`, review the changed
   hooks and trust them. A session that autopilot or `runner.py` starts skips them too, and nobody reads its
   warning. Source: the Codex documentation alone ("Review and trust hooks", developers.openai.com/codex/hooks,
   read 2026-12-31); not tried in a Codex session. Trusting them here does not end the ban of step 2: `main` and
   every other branch hold the old hook commands until the merge.
5. Run `python -m unittest discover -s sdlc/tools/tests -p "test_guard*.py"` and
   `python -m unittest discover -s sdlc/tools/tests -p test_tools.py -k GuardTests`: both pass. Then run all tool
   tests the way the project's checks do (`python -m unittest discover -s sdlc/tools/tests` or
   `python -m pytest -q sdlc/tools/tests`): no test fails.
6. Ask the guard itself, from the project root in Git Bash or another POSIX shell. The first prints a refusal
   and exit code 2, the second only exit code 0:
   `echo '{"tool_name":"Bash","tool_input":{"command":"gh workflow run deploy-vps.yml"}}' | python sdlc/tools/guard_command.py; echo $?`
   `echo '{"tool_name":"Bash","tool_input":{"command":"git push -u origin feature/x"}}' | python sdlc/tools/guard_command.py; echo $?`
   On path B ask Droid's launcher the same way: `"tool_name":"Execute"` in both lines, and
   `SDLC_PLATFORM=factory python sdlc/tools/hook.py guard` in place of `python sdlc/tools/guard_command.py`.
7. Commit, open the pull request, and let the project's checks run. Before the merge, stop autopilot and close
   Codex in every other clone and worktree of the project, on every person's computer and on the one that runs
   autopilot: a session that takes the new `main` gets the changed hooks. On path A close Droid there, for good.
8. After the merge, there and in this checkout: pull, do step 4, and only then start Codex or autopilot again,
   on `main` or on a branch that holds the new `main`. Every work branch that was open before the merge takes the
   new `main` first (merge or rebase), in every clone and worktree, before Codex or autopilot works on it. Such a
   branch still holds the old hook commands, and the Codex documentation does not say whether hooks that were
   trusted earlier stay trusted once newer ones are trusted. If they do not, Codex skips the guard on that branch
   and shows only a warning at startup.
   Start new sessions of the other harnesses too: a running session keeps the hook commands it started with.
