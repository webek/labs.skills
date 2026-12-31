# Taking the template's guard into a project

For a project that was created from this template and whose guard then grew on its own. Only a person does this:
the guard blocks agents from changing its own files, the hook launchers, and the hook settings.

Measured (TASK-412..417) for the project guard `sdlc/tools/guard_command.py` blob `40e91b2` with its tests
`sdlc/tools/tests/test_tools.py` blob `7699a38`, against the template guard after TASK-416, blob `24cbe0b`.
If the project's files are other blobs, first add the decisions its newer guard tests assert to a case file
(`sdlc/tools/tests/guard_cases/`, format in `test_guard_cases.py`) and run them against the template's guard.

## What the merge proved

The project's guard tests assert 1229 decisions that can be asked of any guard (a command, a tool call, or a
file, and the answer allow or refuse). All of them are in `sdlc/tools/tests/guard_cases/`, each with the
template's answer, and `test_guard_cases.py` checks every one:

| Decisions | Count | Where |
|---|---|---|
| Same answer before the merge | 921 | `TASK-417-project-guard.json` |
| The project's tests expect a refusal, the template allowed before the merge, refuses now | 232 | `TASK-412.json` (77), `TASK-413.json` (74), `TASK-414.json` (43), `TASK-415.json` (19), `TASK-416.json` (19) |
| The template refuses, the project expected allow | 65 | `TASK-417-project-guard.json`, groups with `"project": "allow"` |
| The template allows, the project expected refuse | 11 | `TASK-417-project-guard.json`, groups with `"project": "refuse"` |

The 38 decisions of `TASK-415.json` and `TASK-416.json` are refused by neither guard before the merge: the
project's tests name them as open gaps (an expected failure) or as a rule designed but not applied (its TA-499).
For the project they are new protection, not protection it would lose.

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

Not carried over (102 of the 1331 assertions of the project's guard tests):
- 11 decisions on inputs of its size cap, deadline, and work budget. The template bounds the time instead: a
  watchdog refuses a command whose check takes longer than `BUDGET_SECONDS` (5 s);
- 30 decisions on fixtures for the spec gate and the tool-owned files, where the template has its own tests of
  the same name;
- 58 assertions that are no decision on a command (helpers of the project's reader, payload and wrapper
  handling, timing), and 3 that repeat a decision of the same test.

## What changes for agents in the project

- `sdlc/tools/sync_adapters.py` and `sdlc/harnesses.json` become files that only people change (TASK-416).
- A shell command that writes a tool-only file is refused (redirect, copy, `tee`, `sed -i`, Python write code).
- `gh workflow run` and a workflow dispatch through `gh api` are refused for every workflow whose name, file, or
  input holds `deploy`, `release`, `publish`, `rollback`, or `prod`, and for a workflow given by number. No list
  of project workflow names is kept: `deploy-vps.yml` and "Deploy to VPS" are refused by the word `deploy`.
- Text in double quotes that names a refused command is refused (see above).

## What to take

| File | Take | Note |
|---|---|---|
| `sdlc/tools/guard_command.py` | the whole file | the project's reader (its own `lex`, `masked_mentions`, `baseline_check`) goes; the template's readings replace it |
| `sdlc/tools/hook.py`, `hook.sh`, `hook.ps1` | the whole files | the template's are newer: Python 3.11+ started with `-P`, a refusal also on stdout for GitHub Copilot, the payload read as UTF-8 in PowerShell |
| `.claude/settings.json` | the whole file | only the 12 hook commands differ: each runs in sh and in PowerShell and names its source (`SDLC_HOOK_SOURCE`) |
| `sdlc/tools/sync_adapters.py` | the whole file | `claude_hook_command`, `copilot_hook_command`, the `-P` launcher; it checks that `settings.json` holds exactly these commands. The project's file has nothing the template's lacks |
| `.claude/agents/code-reviewer.md` | only the `command:` line of its hook (line 14) | the rest of the file is the project's |
| `.claude/agents/security-auditor.md` | only the `command:` line of its hook (line 13) | the rest of the file is the project's |
| `sdlc/REFERENCE.md` | the chapter `Hooki i guard` from its heading up to the heading `### Hook Stop` | replaces the project's description of its own reader |
| `sdlc/standards/git.md` | the bullet that starts with "Message text on the command line goes where no shell expands it" | the project keeps its paragraph "Scenario 5 in detail" |
| `sdlc/tools/spec.py` | in `RULES`, rule 3: the sentence in brackets about passing a message in single quotes or with `-F` | everything else in the project's file stays (its checkout root, its slug rule, its turn budget) |
| `sdlc/tools/tests/test_guard_cases.py`, `test_guard_merge.py`, `guard_cases/` | whole | the decisions as data |
| `sdlc/tools/tests/test_guard_prompt.py`, `test_guard_gh.py` | whole | the rules that keep agents from recording a person's decision (TASK-467, TASK-480) and the reading of `gh api` (TASK-482); the pattern of step 4 runs them too |
| `sdlc/tools/tests/test_tools.py` | the class `GuardTests` | replaces the project's `GuardTests`; keep the project's other test classes |
| `.claude/skills/sdlc-platform-update/SKILL.md` | nothing | the project's text already says that people change `sync_adapters.py` and `harnesses.json` |

Not compared here: `sdlc/hooks/` (the git hooks). Compare them with `git diff --no-index` before the hand-over.

## Steps

1. In the project, on a work branch: confirm the two blobs above
   (`git rev-parse HEAD:sdlc/tools/guard_command.py`, `git rev-parse HEAD:sdlc/tools/tests/test_tools.py`).
2. Copy the whole files from the template's `main` and make the partial edits of the table.
3. Run `python sdlc/tools/sync_adapters.py`, then `python sdlc/tools/sync_adapters.py --check`: it prints
   `adapters up to date` (it regenerates `.factory/`, `.github/hooks/`, `.github/agents/`, `.agents/skills/`,
   `.codex/`).
4. Run `python -m unittest discover -s sdlc/tools/tests -p "test_guard*.py"` and
   `python -m unittest discover -s sdlc/tools/tests -p test_tools.py -k GuardTests`: both pass.
5. Ask the guard itself, from the project root in Git Bash or another POSIX shell. The first prints a refusal
   and exit code 2, the second only exit code 0:
   `echo '{"tool_name":"Bash","tool_input":{"command":"gh workflow run deploy-vps.yml"}}' | python sdlc/tools/guard_command.py; echo $?`
   `echo '{"tool_name":"Bash","tool_input":{"command":"git push -u origin feature/x"}}' | python sdlc/tools/guard_command.py; echo $?`
6. Commit, open the pull request, and let the project's checks run. Start a new agent session afterwards: a
   running session keeps the hook commands it started with.
