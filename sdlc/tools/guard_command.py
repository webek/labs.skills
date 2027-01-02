#!/usr/bin/env python3
"""Block agent actions from the AGENTS.md "Never" list and actions reserved for humans.

Claude Code PreToolUse hook (via sdlc/tools/hook.sh guard). Reads the hook payload from stdin:
  Bash / PowerShell          tool_input.command is parsed command by command
  Edit / Write / MultiEdit   tool_input.file_path is checked against files only tools or humans write, and
                             code paths need a task spec for the current branch (spec gate, SDLC_SPEC_GATE=off
                             in the harness environment switches it off for a person's own session)
Manual test:  guard_command.py "<command>"
Scoped write: guard_command.py --only-write <prefix>...  (frontmatter hook of a subagent that may
              write only some documents, e.g. the security-auditor)
Exit 2 blocks the action and explains why on stderr; under SDLC_PLATFORM=copilot the reason also goes to stdout as
GitHub Copilot's decision JSON (refuse).

This is defense in depth. The real controls are the GitHub rulesets and environments set up by
sdlc/tools/github_setup.py: nothing reaches main, release/*, a v* tag, or production without them.
The command patterns are regexes over the command text: a hint that stops honest mistakes and the
obvious forms, not a security boundary. A process with a shell can always write a file another way
(an interpreter, a script file, an encoded command), so decisions reserved for people stay with
people through the permission rules, the reviewers, and the GitHub controls.
"""
from __future__ import annotations

import faulthandler
import functools
import json
import os
import posixpath
import re
import subprocess
import sys
import threading
from pathlib import Path, PurePosixPath

PROTECTED_BRANCH = re.compile(r"^(?:main|master|develop|release/.+)$")
WORK_BRANCH = re.compile(r"^(?:feature|fix|hotfix|backport)/\S+$")
RELEASE_TAG = re.compile(r"^v\d")
TOKEN = re.compile(r"""&&|\|\||[;|&\n`]|(?:[^\s;|&"'`]|"(?:\\.|[^"\\])*"|'[^']*')+""")
# lex() returns what TOKEN.findall() returns, in linear time, from TOKEN's parts: an operator, a stretch of a word
# outside "..." (WORD_PART), and an opening " with all it could quote (QUOTED).
OPERATOR = re.compile(r"&&|\|\||[;|&\n`]")
WORD_PART = re.compile(r"""(?:[^\s;|&"'`]|'[^']*')+""")
QUOTED = re.compile(r'"(?:\\.|[^"\\])*')
SEPARATORS = {"&&", "||", ";", "|", "&", "\n", "`"}
# Words before the command that runs: wrappers, and the keywords a shell puts there (if x; then y, while x; do y, ! x).
WRAPPERS = {"sudo", "env", "nohup", "time", "command", "exec", "xargs", "nice", "call", "&", ".",
            "if", "then", "elif", "else", "while", "until", "do", "!", "coproc"}
SHELLS = {"bash", "sh", "zsh", "dash", "pwsh", "powershell", "pwsh.exe", "powershell.exe", "cmd", "cmd.exe"}
GIT_GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
DANGEROUS_TARGETS = re.compile(r"^(?:/|~|~/|\$HOME|\$env:USERPROFILE|\.|\./|\.\.|\.\./?|\*|\./\*|\.git/?|[A-Za-z]:[\\/]?|/[a-z]/?)$")

# Answer and decision files (questions.py, human_input.py) and the commands that write them.
ANSWER_PATH = re.compile(r"(?:^|[\\/])(?:context[\\/]+team[\\/]+[^\\/]*-decision-[^\\/]*|\.sdlc[\\/]+answers\.json)$")
WRITE_VERBS = {"tee", "tee-object", "set-content", "add-content", "out-file", "sc", "ac", "cp", "mv", "copy", "move",
               "copy-item", "move-item", "cpi", "mi", "install", "ln", "new-item", "ni", "rename-item", "ren", "rni",
               "mklink", "xcopy", "robocopy", "rsync", "export-clixml", "export-csv", "epcsv", "start-transcript"}
COPY_VERBS = {"cp", "mv", "copy", "move", "copy-item", "move-item", "cpi", "mi", "install", "ln", "rename-item",
              "ren", "rni", "xcopy", "robocopy", "rsync"}
DESTINATION_FLAGS = ("-destination", "-newname", "-target")


def long_option(arg: str, name: str) -> bool:
    """arg is GNU's --name or an abbreviation of it (getopt takes every prefix that fits one option), with or without
    =value: --target-directory, --target-dir=x, --t."""
    option = arg.split("=")[0]
    return len(option) > 2 and f"--{name}".startswith(option)


def destination_flag(flag: str, exe: str = "") -> bool:
    """flag names the destination of a copy by exe: GNU's -t and --target-directory, PowerShell's -Destination,
    -NewName, and -Target, also shortened. rsync has no such flag: its -t keeps times and its -target is the cluster
    -t -a -r -g -e t, so its destination is a plain word."""
    low = flag.lower()
    if exe == "rsync":
        return False
    if flag == "-t" or long_option(low, "target-directory"):  # GNU -T is not -t
        return True
    return len(low) >= 3 and low.startswith("-") and not low.startswith("--") and any(
        f.startswith(low) for f in DESTINATION_FLAGS)
REDIRECT = re.compile(r"^(?:\d|\*)?>>?(?P<target>.*)$")
PYTHON = re.compile(r"^(?:python[\d.]*w?|pyw?|pypy[\d.]*)(?:\.exe)?$")
CLAUDE = {"claude", "claude.exe", "claude.cmd", "claude-code"}
SKIP_PERMISSIONS = {"--dangerously-skip-permissions", "--allow-dangerously-skip-permissions"}
QUESTIONS_CODE = re.compile(r"\b(?:import\s+questions|from\s+questions\s+import)\b"
                            r"|\b(?:import_module|__import__)\s*\(\s*['\"]questions['\"]")
QUESTIONS_CALL = re.compile(r"\b(?:answer|submit|discard|write_decision|save)\s*\("
                            r"|\bgetattr\s*\([^,]+,\s*['\"](?:answer|submit|discard|write_decision|save)['\"]")
AUTOPILOT_CODE = re.compile(r"\b(?:import\s+autopilot|from\s+autopilot\s+import)\b")
AUTOPILOT_CALL = re.compile(r"\b(?:cmd_run|main|run_round)\s*\(")
# On Windows cmd.exe and shutil.which look in the current folder before PATH, so a file like python.cmd in the
# project would run instead of the interpreter the hooks need, or instead of a harness autopilot starts.
# Extensions from the default PATHEXT; .js/.jse only for interpreter names, since claude.js or sh.js are plausible
# source files.
PLANTED_PROGRAM = re.compile(r"^(?:(?:python[\d.]*w?|pyw?|pypy[\d.]*)\.(?:js|jse)"
                             r"|(?:python[\d.]*w?|pyw?|pypy[\d.]*|sh|bash|claude|droid|codex|copilot)"
                             r"\.(?:exe|com|bat|cmd|vbs|vbe|wsf|wsh|msc))$", re.I)
HUMAN_PROGRAMS = ("a file named like an interpreter or harness program (python.cmd, py.bat, droid.exe, ...) would run "
                  "instead of the real program on Windows; the factory never needs one")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(?P<tag>[A-Za-z_][A-Za-z0-9_]*)\1")
HUMAN_ANSWERS = ("answers come from people (dashboard Questions view, chat, decision file); agents run questions.py "
                 "pending, applied, or wait")
HUMAN_FILES = ("decision files and .sdlc/answers.json are written for people by the dashboard, the chat hook, or "
               "questions.py, not by shell writes or copies")
HUMAN_AUTOPILOT = "autopilot is started by a person from a terminal, never by an agent"
HUMAN_PROMPT = ("human_input.py records the decisions of a person from what the person types, so only the prompt hook "
                "of the harness runs it; read or edit it freely, and test it with test_intent.py")
# The recorder of a person's decisions (prompt_hook): the launchers that start it with the word prompt, the modules that
# run the file named after them, and Python code that calls it after an import at the start of a statement (prompt_code)
# or runs its file. Code that only names it does not match.
PROMPT_LAUNCHERS = {"hook.sh", "hook.ps1"}
PROMPT_RUNNERS = {"cprofile", "profile", "trace", "pdb", "runpy"}
PROMPT_NAME = re.compile(r"human_input|hook\.(?:sh|ps1)", re.I)
PROMPT_IMPORT = re.compile(r"(?:^|[;:\n])[ \t]*(?:import\s+(?:[\w.]+(?:\s+as\s+\w+)?\s*,\s*)*(?:[\w.]+\.)?human_input\b"
                           r"|from\s+[\w.]+\s+import\s+(?:\(\s*)?(?:\w+(?:\s+as\s+\w+)?\s*,\s*)*human_input\b)")
PROMPT_CALL = re.compile(r"(?<!unittest)\.\s*(?:main|record|write_decision|state_tool)\s*\(")
PROMPT_RUN = re.compile(
    r"(?:^|[;:\n])[ \t]*from\s+(?:[\w.]+\.)?human_input\s+import\b(?:\s*\([^)]{0,400}|[^\n;]*)"
    r"(?:\b(?:main|record|write_decision|state_tool)\b|\*)"
    r"|\b(?:import_module|__import__)\s*\(\s*['\"](?:[\w.]+\.)?human_input['\"]\s*\)" + PROMPT_CALL.pattern +
    r"|\brun_(?:path|module)\s*\([^\n]{0,200}\bhuman_input\b"
    r"|(?:\bexecutable|['\"]python[\d.]*w?(?:\.exe)?['\"])\s*,\s*(?:['\"]-[^'\"\n]*['\"]\s*,\s*)*"
    r"[^,\n]*\bhuman_input\.py\b")
# PowerShell with the path in parentheses, as in .claude/settings.json: & (Join-Path $root 'sdlc/tools/hook.ps1') prompt
PROMPT_JOINED = re.compile(r"&\s*\([^\n;|&]*\bhook\.ps1['\"]?\s*\)\s+(?:-kind[\s:]\s*)?['\"]?prompt\b"
                           r"|(?<![\w.])(?:python[\d.]*w?(?:\.exe)?|pyw?)['\"]?\s+(?:-\S+\s+)*"
                           r"\((?:[^\n;|()]|\([^\n;|()]*\))*\bhuman_input\.py['\"]?\s*\)", re.I)
# A call of a factory tool that is a person's decision holds a word of each set, in any order that argparse takes:
# options, --by=x, and -- may stand before and between them (factory_decision).
DECISION_WORDS = {"state": ({"gate"}, {"approved", "approved-with-changes", "rejected"}), "flow": ({"set"},)}
HUMAN_DECISIONS = ("gate decisions and the collaboration profile are recorded by people: the dashboard, a "
                   "'G1 approved' chat message, or a decision file; agents run state.py gate ... pending, flow.py show")
DECISION_FILE = re.compile(r"^context/team/[^/]*-decision-[^/]*$")
# Files a harness reads hooks, the switch that turns them off (disableAllHooks, hooksDisabled), or permissions from
# (Claude Code, GitHub Copilot CLI, Factory Droid, Codex; project or home folder), the PowerShell profile (loaded
# when a harness starts PowerShell without -NoProfile), and the guard's own launchers: an agent that writes, moves,
# or deletes one could switch off or get around the guard of later sessions (guard_config). GUARD_FOLDERS hold
# them: removing or moving such a folder, or copying a folder onto it, has the same effect.
GUARD_CONFIG = re.compile(r"(?:^|/)(?:\.claude/settings(?:\.local)?\.json|\.github/hooks/[^/]+\.json"
                          r"|\.github/copilot/settings(?:\.local)?\.json"
                          r"|\.copilot/(?:settings\.json|permissions-config(?:\.json)?|hooks/[^/]+\.json)"
                          r"|\.factory/(?:settings(?:\.local)?\.json|hooks\.json|hooks/hooks\.json)"
                          r"|\.codex/(?:config\.toml|hooks\.json)"
                          r"|(?:documents/(?:windows)?powershell|\.config/powershell)/(?:[^/]*_)?profile\.ps1"
                          r"|\$profile(?:\.\w+)?|sdlc/tools/(?:hook\.(?:sh|ps1|py)|guard_command\.py))$", re.I)
GUARD_FOLDERS = re.compile(r"(?:^|/)(?:\.claude|\.github(?:/hooks|/copilot)?|\.copilot(?:/hooks)?|\.factory(?:/hooks)?"
                           r"|\.codex|documents/(?:windows)?powershell|\.config/powershell|sdlc(?:/tools)?)$", re.I)
HUMAN_CONFIG = ("hooks, hook switches, and permissions of the agent harnesses and the factory guard are changed "
                "by people")
# A last path segment that is not one plain name stands for its folder (config_match): a wildcard, a brace list
# ({a,b}; ${name} is a variable), or an 8.3 short name left as written (SETTIN~1.JSO).
WILD_NAME = re.compile(r"[*?[]|(?<!\$)\{|~\d")
PATHSPEC_MAGIC = re.compile(r"^:(?:\([^)]*\)|[/!^]+)")  # git pathspec magic: :(top)x, :/x, :!x
GIT_WILDCARD = ("git rm with a wildcard in the first path segment also reaches the harness folders (git's * matches "
                "/): name the folder or the files")
# Commands that remove, empty, or download over every path they name (dd writes only of=path). Only a download names
# URLs, so only there a word with :// is not a path: rm x://../.claude/settings.json climbs out of a folder named x:.
DOWNLOAD_VERBS = {"curl", "curl.exe", "wget", "wget.exe", "invoke-webrequest", "iwr", "invoke-restmethod", "irm"}
CLOBBER_VERBS = DOWNLOAD_VERBS | {"rm", "rmdir", "rd", "unlink", "del", "erase", "remove-item", "ri", "truncate",
                                  "clear-content", "clc", "dd"}
MOVE_VERBS = {"mv", "move", "move-item", "mi", "rename-item", "ren", "rni"}
RENAME_VERBS = {"rename-item", "ren", "rni"}  # the new name lands in the source's folder
FOLDER_COPIES = {"xcopy", "robocopy"}  # copy what is inside a source folder, not the folder
LINK_VERBS = {"mklink", "new-item", "ni"}  # can make a folder that is a link to another one
# The GNU copies take -t <folder> (also as -rt <folder>) and -T. Their short options without a value (GNU, BSD,
# busybox); -S and -t take one, for install also -g, -m, and -o.
GNU_SHORT = {"cp": "abcdfHilLNnPpRrsTuvXxZ", "mv": "bfhinTuvZ", "install": "bCcDdpsTUvZ", "ln": "bdFfhiLnPrsTvw"}
GNU_COPIES = set(GNU_SHORT)
COPILOT = {"copilot", "copilot.exe", "copilot.cmd", "copilot.ps1"}
# Fail-closed budgets: a harness lets the call through when its hook times out (15 s). A copy or move with more
# destination and source pairs than PAIR_LIMIT is refused at once, and a check that still runs after BUDGET_SECONDS
# (a slow path lookup, a very long command) is refused by watchdog(), a second later also inside one long regex call.
PAIR_LIMIT = 2500
BUDGET_SECONDS = 5.0
HUMAN_BUDGET = ("the guard cannot check this command in time (too many operands or a slow path lookup): split it, or "
                "name the destination of a copy or move (cp -t <folder>, -Destination <folder>)")
# Brace lists (braces): a shell word is read as quoted stretches and escaped characters, which are text, and as {,
# ${, }, commas, the .. of a sequence (not the one right before a }), and runs of other characters. SEQUENCE is what
# the braces of {1..3} and {a..e..2} hold.
BRACE_PIECE = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|\\[^'"]|\$\{|\.\.(?!\})|[{},]|[^{},'"\\$.]+|.""", re.S)
SEQUENCE = re.compile(r"([+-]?[0-9]+|[A-Za-z])\.\.([+-]?[0-9]+|[A-Za-z])(?:\.\.[+-]?[0-9]+)?")
BRACE_LIMIT = 1024  # the words the brace lists of a command may add, and the length of a word that holds a list
HUMAN_BRACES = (f"the brace lists of this command are too large to check (more than {BRACE_LIMIT} words, or a list in "
                f"a word of more than {BRACE_LIMIT} characters): count with seq or a for ((...)) loop, put text that "
                "is no list in quotes, or split the command")
# bash's quoting where it differs from the parser here (bash_quotes): outside quotes a backslash takes the next
# character, a quote too, and $'...' ends at the first ' without a backslash before it. $$ is the shell's PID, so
# the ' after it opens an ordinary stretch; a $ or \$ right before \' or \" is a character and no start of $'...'
# or $"...". A stretch that nothing closes runs to the end.
BASH_QUOTE = re.compile(r"""\\(['"])|(\\?\$)(?=\\['"])|\\.|\$\$(?!\\['"])|(\$')((?:\\.|[^'\\])*)'?"""
                        r"""|'[^']*'?|"(?:\\.|[^"\\])*"?|[^\\'"$]+|.""", re.S)
# The whole of bash's reading (bash_reading), piece by piece. Outside "..." (BASH_CODE): a backslash before a line
# break joins the two lines (gone) and any other backslash makes the next character text (esc); $'...' holds ANSI-C
# escapes (ansi); a " opens a stretch (text) and so do (, $(, <(, >(, and ${ up to their ) or } (open, close); `...`
# is code with its own backslashes (tick); a # that starts a word starts a comment (hash; blank is what ends a word);
# $$ is the shell's PID, so the ' after it opens an ordinary stretch, and a $ before a backslash is a character
# (dollar). Inside "..." (BASH_TEXT) a backslash counts only before \, ", $, `, and a line break, and $(, ${, and `
# hold code. A stretch that nothing closes runs to the end. A backslash before a line break inside a run of plain
# characters stays in the run, so ca\<line break>se is one piece, and is dropped from it.
BASH_CODE = re.compile(r"""(?P<gone>\\\n)|(?P<esc>\\.?)|(?P<ansi>\$'(?P<body>(?:\\.|[^'\\])*)'?)|(?P<single>'[^']*'?)"""
                       r"""|(?P<text>\$?")|(?P<tick>`(?P<run>(?:\\.|[^`\\])*)`?)|(?P<open>[$<>]?\(|\$\{)"""
                       r"""|(?P<close>[)}])|(?P<hash>\#)|(?P<blank>[\s;|&<>]+)|(?P<dollar>\$(?=\\))"""
                       r"""|(?P<plain>\$\$|(?:[^\\'"$`()}#\s;|&<>]|\\\n)+|.)""", re.S)
BASH_TEXT = re.compile(r"""(?P<gone>\\\n)|(?P<esc>\\[\\"$`])|(?P<tick>`(?P<run>(?:\\.|[^`\\])*)`?)|(?P<open>\$[({])"""
                       r"""|(?P<text>")|(?P<plain>\\.?|[^\\"$`]+|.)""", re.S)
# The escapes of $'...' (ansi_c): \xHH, \NNN, \uHHHH, \UHHHHHHHH, \cX, and one character (\n, \e, \', \\).
ANSI_C = re.compile(r"\\(?:x([0-9A-Fa-f]{1,2})|([0-7]{1,3})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|c(.)|(.))", re.S)
ANSI_NAMES = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
              "\\": "\\", "'": "'", '"': '"', "?": "?"}
# Case statements (case_piece): CASE_MARKS is what bash_reading keeps among its open stretches for a statement that
# nothing ended yet: a case before its word, before its in, in a pattern, and in the commands of a pattern; a [[
# test; the word function before its name; the name after function or coproc. NO_COMMANDS are the stretches that
# hold no commands: text, ${...}, a [[ test, and (( for a ( that opens no command list (an array, the () of a
# function, arithmetic). STARTERS are the keywords after which a command starts (also time -p -- and coproc NAME);
# REDIRECT_END is a stretch of blanks and operators that ends in a redirect, so the word after it is a target.
CASE_MARKS = ("case", "word", "in", "body", "[[", "function", "name")
NO_COMMANDS = ('"', "{", "q{", "((", "[[")
STARTERS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "time", "coproc"}
REDIRECT_END = re.compile(r"[<>][&|]?\s*$")
# Groups (nested): the last group of BRACKET is a bracket outside quotes, escapes, and ${name}; PAREN is the same
# with { and } as text. GROUP is the word that stands for a group in the command that holds it. Redirects
# (plain_words): the first group of REDIRECT_PIECE is a stretch of a word without an operator, the second an
# operator (only << takes a dash: >- writes the file -); NAMED_FD is the {name} or {name[i]} that stands for a
# file descriptor before an operator. ASSIGNED is an assignment that strip_wrappers keeps (x+=1, x[0]=1); bash runs
# the words after it (wrapped).
BRACKET = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|\\.|\$\{[^{}]*\}|([(){}])""", re.S)
PAREN = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|\\.|([()])""", re.S)
GROUP = "()"
REDIRECT_PIECE = re.compile(r"""((?:'[^']*'|"(?:\\.|[^"\\])*"|\\.|[^<>'"\\])+)|(<<-|[<>][<>&|]*)""", re.S)
NAMED_FD = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*(?:\[[^]]*\])?\}")
ASSIGNED = re.compile(r"[A-Za-z_]\w*(?:\[.*\])?\+?=", re.S)
# PowerShell puts words before the command of a statement, with no bracket between them: the targets and the operator
# of an assignment ($r = x, [int]$r += x, $a, $b = x, @{ k = x }), the variable of foreach (foreach ($f in x)), and
# return, throw, or exit. PS_LEADS: the assignment operators, behind which a command may start (behind). PS_GLUED:
# such an operator written without a space, at the start of a word or behind a variable, which may have a type
# before it (spaced). PS_KEYWORDS: skipped like wrappers (strip_wrappers). PS_CONTINUED: a backtick before a line
# break, which is white space for PowerShell, so the line goes on (readings).
PS_LEADS = {"=", "+=", "-=", "*=", "/=", "%=", "??="}
PS_GLUED = re.compile(r"(\$[^=]*?|\[[^=$]*\$[^=]*?)?((?:[-+*/%]|\?\?)?=)(?!=)")
PS_KEYWORDS = {"return", "throw", "exit"}
PS_CONTINUED = re.compile(r"`(?:\r\n?|\n)")
WRAPPED_LIMIT = 32  # the readings of one command behind its wrappers' options (wrapped), and behind its lead words
HUMAN_WRAPPERS = ("too many options stand between a wrapper (sudo, env, nice, xargs, ...) and the command it runs, or "
                  "too many assignment operators like = stand before a command, to check each reading (more than "
                  f"{WRAPPED_LIMIT}): run the command without the wrapper or split it")

INFRASTRUCTURE = "infrastructure changes run only from CI after gate approval"
CLUSTER = "cluster changes need a human"
PUBLISHING = "publishing packages is an external commitment"
# Whole-command patterns for tools without structured parsing here.
PATTERNS: list[tuple[str, str]] = [
    (r"\b(terraform|tofu)\s+(apply|destroy)\b", INFRASTRUCTURE),
    (r"\bpulumi\s+(up|destroy)\b", INFRASTRUCTURE),
    (r"\bkubectl\s+(delete|drain)\b", CLUSTER),
    (r"\baz\s+group\s+delete\b|\baws\s+\S+\s+delete-|\bgcloud\s+.*\bdelete\b", "deleting cloud resources is a one-way door"),
    (r"(?i)\bdrop\s+(database|schema)\b", "dropping databases is a one-way door"),
    (r"\b(npm|pnpm|yarn)\s+publish\b|\bdotnet\s+nuget\s+push\b|\btwine\s+upload\b|\bcargo\s+publish\b",
     PUBLISHING),
    (r"(?i)SDLC_ALLOW_MAIN_PUSH", "the main-push escape hatch is for humans only"),
    (r"(?i)SDLC_SPEC_GATE", "the spec gate is switched off only by a person, when starting the harness"),
    (r"\bstate\.py\b.*\bgate\s+G[1-3]\s+(approved|approved-with-changes|rejected)\b",
     "gate decisions are recorded by humans: the dashboard, a 'G1 approved' chat message, or a decision file"),
    (r"\bflow\.py\b.*\bset\b|\bflow\.py\b.*\binit\b.*--force", "the collaboration profile (team/solo) is changed by humans"),
    (r"\bgithub_setup\.py\b.*\bapply\b", "GitHub rulesets and environments are applied by a repository admin"),
    (r"core\.hooksPath(?!\s+sdlc/hooks)\s*=?\s*\S", "git hooks stay at sdlc/hooks"),
    (r"\bhttp\.server\b.*(--bind|-b)\s+(0\.0\.0\.0|::)(\s|$)",
     "serving files to the network is done by a human (sdlc-ux-mockups: View on a phone)"),
]

# Files that only factory tools or humans write (repository-relative, POSIX).
TOOL_ONLY_FILES = [
    (".sdlc/state.json", "use sdlc/tools/state.py"),
    (".sdlc/flow.json", "the collaboration profile is changed by humans (flow.py set)"),
    (".sdlc/context-index.json", "use sdlc/tools/context.py"),
    (".sdlc/answers.json", "people answer in the dashboard; agents run questions.py pending / applied"),
    (".sdlc/usage/", "written by the Claude Code status line and hooks (sdlc/tools/usage.py)"),
    (".sdlc/events/", "use sdlc/tools/events.py emit"),
    ("docs/traceability.md", "generated: python sdlc/tools/trace_check.py --write"),
    ("docs/00-discovery/sources.md", "generated: python sdlc/tools/context.py register"),
    (".factory/", "generated: python sdlc/tools/sync_adapters.py"),
    (".github/agents/", "generated: python sdlc/tools/sync_adapters.py"),
    (".github/hooks/", "generated from .claude/settings.json: python sdlc/tools/sync_adapters.py"),
    (".agents/skills/", "generated from .claude/skills: python sdlc/tools/sync_adapters.py"),
    (".codex/", "generated from .claude/ and sdlc/models.json: python sdlc/tools/sync_adapters.py"),
    (".claude/settings.json", "hooks and permissions are changed by humans"),
    ("sdlc/tools/guard_command.py", "the factory guard is changed by humans"),
    ("sdlc/tools/hook.py", "the factory guard is changed by humans"),
    ("sdlc/tools/hook.sh", "the factory guard is changed by humans"),
    ("sdlc/tools/hook.ps1", "the factory guard is changed by humans"),
    ("sdlc/tools/sync_adapters.py", "it writes the hook configuration of every harness; it is changed by humans"),
    ("sdlc/harnesses.json", "harness command lines and permission flags are changed by humans"),
    ("backlog/tasks/", "use the backlog CLI (sdlc/standards/backlog.md)"),
    ("backlog/completed/", "use the backlog CLI (sdlc/standards/backlog.md)"),
]
# Spec gate: in a factory project (tasks/_template.yaml exists) code is written only on a branch that has a
# planned task spec, so every change, a client's bug included, is analysed and planned first (sdlc-bugfix).
# Paths below are documents, specs, board, and factory files, which never need a spec.
SPEC_FREE = ("docs/", "backlog/", "tasks/", "context/", "changes/", ".sdlc/", "sdlc/", ".claude/", ".agents/",
             ".factory/", ".codex/", ".github/agents/", ".github/hooks/", ".github/ISSUE_TEMPLATE/")
TICKET_IN_BRANCH = re.compile(r"[A-Z][A-Z0-9]*-\d+")
SPEC_GATE = ("code is written only from a planned task spec ({detail}). A bug or an ad-hoc request goes through "
             "sdlc-bugfix first: explorer locates, task-planner reproduces, finds the root cause and writes "
             "tasks/<ID>.yaml (spec.py validate --strict), then the developer works on the spec's branch")
SECRET_FILE = re.compile(r"(^|/)\.env(\.(?!example$)[^/]*)?$")


def split_heredocs(command: str) -> tuple[str, list[tuple[str, str]]]:
    """The command without heredoc bodies, plus (line that opened it, body) for each heredoc."""
    lines, out, bodies, i = command.split("\n"), [], [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        for m in HEREDOC.finditer(line):
            body = []
            while i < len(lines) and lines[i].strip() != m["tag"]:
                body.append(lines[i])
                i += 1
            i += 1  # the terminator line
            bodies.append((line, "\n".join(body)))
    return "\n".join(out), bodies


def check_code(code: str) -> str | None:
    """Python source run by an agent (python -c, a heredoc fed to python)."""
    if QUESTIONS_CODE.search(code) and QUESTIONS_CALL.search(code):
        return HUMAN_ANSWERS
    if AUTOPILOT_CODE.search(code) and AUTOPILOT_CALL.search(code):
        return HUMAN_AUTOPILOT
    return None


def listed(word: str) -> list[str]:
    """The items of a PowerShell list (a.txt,b.txt or @(a,b)), also when one of them is a URL."""
    return [w for w in word.removeprefix("@(").split(",") if w]


def write_operands(args: list[str], exe: str = "") -> tuple[list[str], list[str]]:
    """(words, destinations) of a write command: words are the arguments that are not options plus values bound to
    an option (-Path:x, --output=x); destinations are the values of -Destination, -NewName, -Target, -t, and
    --target-directory, bound or not (destination_flag: none for rsync). A PowerShell list counts as its items
    (listed)."""
    words, named, i = [], [], 0
    while i < len(args):
        a, i = args[i], i + 1
        if not a.startswith("-"):
            words += listed(a)
            continue
        flag, bound, value = re.match(r"([^:=]*)([:=]?)(.*)", a).groups()
        if destination_flag(flag, exe):  # PowerShell accepts -Dest and -Destination:value
            if not bound and i < len(args):
                value, i = args[i], i + 1
            named += listed(value)
        else:
            words += listed(value)
    return words, named


def cluster(exe: str, arg: str) -> str:
    """The letters of arg when it is a cluster of short options of the GNU copy exe: of any length when every letter
    is an option of exe (GNU_SHORT: cp -afrTv; the last may take a value, as in cp -rt <folder>), and any letters up
    to four, because another cp than GNU's may know more. "" for the rest (-Recurse, -LiteralPath). A PowerShell
    parameter cut short can look like a cluster too (-PassT, -PspaTH for cp), so copy_config reads -T both ways."""
    known = re.fullmatch(rf"-[{GNU_SHORT[exe]}]*[Stgmo]?", arg)
    return arg[1:] if known or re.fullmatch(r"-[A-Za-z]{1,4}", arg) else ""


def gnu_flag(exe: str, args: list[str], letter: str, name: str, long: bool = True) -> bool:
    """A GNU option of exe among args: --name, also abbreviated (long_option), or its letter in a short cluster
    (cluster: -rT, -al, -sfn, -afrTv). long=False: only in a cluster of up to four letters, as before clusters of
    any length were read; for an option that allows a command (ln -s), so a longer cluster only adds refusals."""
    return any(long_option(a, name) or letter in cluster(exe, a) and (long or len(a) < 6) for a in args)


def copied_name(exe: str, source: str) -> str:
    """The name a copy of source gets inside a destination folder; "" when what is inside the source is copied
    (xcopy, robocopy, a source ending in / or /.), so the destination folder itself is written."""
    src = re.sub(r"[\\/]+", "/", source)
    return "" if exe in FOLDER_COPIES or src.endswith(("/", "/.")) else name_of(src)


def copy_config(exe: str, args: list[str], targets: list[str], words: list[str], named: bool, cwd: str | None) -> bool:
    """What a copy or move does to harness configuration besides writing its destination. It lands <destination>/<name
    of each other word>, a file or a folder: text built from each spelling of the destination, so every word is
    looked up once. With -T the copy is read both ways, as the destination itself (GNU) and under its name (for
    PowerShell's cp, -PassT and -PasT are -PassThru). A move takes away every word before the last (all of them
    with a named destination). A hard link (ln without -s, cp -l) is a second name for its source, so the source
    counts."""
    bare = exe in GNU_COPIES and gnu_flag(exe, args, "T", "no-target-directory")
    names = {s: {copied_name(exe, s)} | ({""} if bare else set()) for s in words}
    moved = (words if named else words[:-1]) if exe in MOVE_VERBS else []
    soft = exe == "ln" and gnu_flag(exe, args, "s", "symbolic", long=False)  # -bfvsn stays refused, like a hard link
    hard = not soft if exe == "ln" else exe == "cp" and gnu_flag(exe, args, "l", "link")
    return (any(guard_config(m, cwd=cwd, folders=True) for m in moved)
            or any(guard_config(s, cwd=cwd) for s in words if hard)
            or any(config_match(config_form(f"{form}/{name}"), folders=True) for t in targets
                   for name in {n for s in words if s != t for n in names[s]} for form in path_forms(t, cwd)))


# Shell writes to the files that only factory tools or people write (TOOL_ONLY_FILES), which check_file refuses
# for the file tools: a redirect, a write verb, a download or another command that writes over a file, sed -i and
# perl -i, and Python code that holds a write call and names such a file. A path the shell makes at run time
# ($D/settings.json) cannot be compared, so there a file name of the guard or of the factory state is enough.
GUARD_NAMES = {"guard_command.py", "hook.py", "hook.sh", "hook.ps1", "sync_adapters.py", "harnesses.json",
               "settings.json", "state.json", "flow.json"}
NOT_LITERAL = ("the write target is not a literal path and its file name is a factory guard or state file name; "
               "use a literal path")
MAX_PARTS = 256  # path segments looked up for one write target; a longer path is refused unchecked (fail closed)
OVERWRITE_VERBS = CLOBBER_VERBS - {"rm", "rmdir", "rd", "unlink", "del", "erase", "remove-item", "ri"}
IN_PLACE_STOP = {"sed": set("efl"), "perl": set("eEMmIxCdDF")}  # option letters whose value is the rest of the word
# The first argument of open() is read for at most 200 characters, so a large input is scanned in linear time.
PY_WRITE = re.compile(r"""\bopen\s*\([^,)]{0,200},\s*(?:mode\s*=\s*)?['"][rbt]*[wax+]"""
                      r"""|\.open\s*\(\s*(?:mode\s*=\s*)?['"][rbt]*[wax+]"""
                      r"""|\.write_(?:text|bytes)\s*\(|\bshutil\.(?:copy\w*|move)\s*\(|\bos\.(?:replace|rename)\s*\(""")
PYTHON_WORD = re.compile(r"(?i)(?<![\w.-])(?:python[\d.]*|py|pypy[\d.]*)(?:\.exe)?(?![\w.-])")
# What python_writes adds to its reason. main() leaves its Q-### sentence out behind it: nothing waits for a person.
TEXT_MATCH = ("The guard matched this text and cannot tell which file the code writes: write any other file with the "
              "Edit or Write tool, or with code that does not name this path")


def tool_only_rule(rel: str) -> str | None:
    """The TOOL_ONLY_FILES reason for rel, a path relative to its checkout with / separators, or None. Compared
    without case, as Windows and macOS open .SDLC/STATE.JSON as .sdlc/state.json."""
    low = rel.lower()
    for prefix, reason in TOOL_ONLY_FILES:
        if low == prefix or (prefix.endswith("/") and low.startswith(prefix)):
            return f"{rel} is not edited directly: {reason}"
    return None


def msys_path(path: str) -> str:
    """The Git Bash form /c/x of a Windows path as C:/x (only on Windows); any other path as it is."""
    m = re.match(r"/([A-Za-z])(?:/|$)", path)
    return f"{m[1].upper()}:/{path[m.end():]}" if m and os.name == "nt" else path


@functools.lru_cache(maxsize=None)
def holding_checkout(path: Path) -> Path | None:
    """The checkout that holds path: path itself or the nearest folder above it that has .git (the rule of
    relative()). Kept per folder, so the write targets of one folder cost one walk up."""
    if (path / ".git").exists():
        return path
    return None if path.parent == path else holding_checkout(path.parent)


@functools.lru_cache(maxsize=None)
def tool_only(path: str, cwd: str | None, names: tuple[str, ...] = ("",)) -> str | None:
    """Why a shell command may not write path: a tool-only file (tool_only_rule) of the checkout that holds it,
    read from cwd with links and 8.3 names resolved, trailing dots, spaces, and :streams dropped (config_form);
    names: the file names a copy lands inside path when it is a folder ("" is path itself). A path the shell makes
    at run time ($, %, a backtick, ~ at its start) is refused by its file name alone (GUARD_NAMES), and a path of
    more than MAX_PARTS segments unchecked. One lookup per distinct target and working folder."""
    if not path or path.startswith("-"):
        return None
    if path.startswith("~") or any(mark in path for mark in "$%`"):
        return NOT_LITERAL if name_of(path).split(":")[0].rstrip(". ") in GUARD_NAMES else None
    full = Path(cwd or ".", msys_path(path))
    if len(full.parts) > MAX_PARTS:
        return HUMAN_BUDGET
    try:
        real = full.resolve()
        rel = real.relative_to(holding_checkout(real) or Path(cwd or ".").resolve()).as_posix()
    except (OSError, ValueError, RuntimeError):  # a path that cannot be read, or one outside the checkout
        return None
    return next(filter(None, (tool_only_rule(config_form(f"{rel}/{name}")) for name in names)), None)


def in_place(base: str, arg: str) -> bool:
    """arg makes sed or perl (base) rewrite the files it names: sed -i, -Ei, -ni, -i.bak, --in-place[=suffix]; perl
    -i, -pi, -lpi, -0pi, -0777pi, -i.bak. Not sed -e's/i/j/' or perl -MList::Util=max: the letters of a word with
    one dash are read from the left, and a letter that takes the rest of the word as its value ends the reading
    (IN_PLACE_STOP; perl's -l and -0 take only digits, so the cluster goes on after them)."""
    if base == "sed" and (arg == "--in-place" or arg.startswith("--in-place=")):
        return True
    if not arg.startswith("-") or arg.startswith("--"):
        return False
    return next((letter == "i" for letter in arg[1:] if letter == "i" or letter in IN_PLACE_STOP[base]), False)


def check_edits(base: str, args: list[str], cwd: str | None) -> str | None:
    """sed or perl (base: the program name without its suffix) with an in-place option (in_place) rewrites every
    file it names: harness configuration and tool-only files are refused; the script is a word like any other."""
    if base not in IN_PLACE_STOP or not any(in_place(base, a) for a in args):
        return None
    paths = [a for a in args if not a.startswith("-")]
    if any(guard_config(p, cwd=cwd) for p in paths):
        return HUMAN_CONFIG
    return next(filter(None, (tool_only(p, cwd) for p in paths)), None)


def python_writes(code: str) -> str | None:
    """Python code that holds a write call (PY_WRITE) and names a tool-only path. Coarse on purpose: a read of such
    a file next to an unrelated write also matches, so the reason says that the text matched and how another file is
    written (TEXT_MATCH). Called only for text that Python runs: python -c, a heredoc opened on a line that names a
    Python interpreter (PYTHON_WORD), and text piped into an interpreter; any other heredoc is data."""
    text = code.replace("\\", "/").lower()
    if PY_WRITE.search(code):
        return next((f"Python code with a write call names {prefix}, and {prefix} is not edited directly: {reason}. "
                     f"{TEXT_MATCH}" for prefix, reason in TOOL_ONLY_FILES if prefix in text), None)
    return None


def check_writes(exe: str, args: list[str], cwd: str | None = None) -> str | None:
    """A write verb at the command position whose argument is a decision file, the answer store, a planted program,
    or harness configuration. A copy or move writes its named destination, else every word after the first (a value
    like -ErrorAction Stop or /Y may follow the destination; with -rt <folder> the first word too, and every word
    of rsync, whose options name files it writes: --log-file=x, --write-batch x); a rename writes in the
    source's folder; copy_config adds what else it does. More than PAIR_LIMIT destination and source pairs
    are refused unchecked (fail closed). A copy, move, or link onto a harness folder that is not there yet would make
    its source that folder (missing_folder). Every target is also checked as a tool-only file (tool_only), for a
    copy also under the name each source gets inside it."""
    if exe not in WRITE_VERBS:
        return None
    words, named = write_operands(args, exe)
    if any(ANSWER_PATH.search(a) for a in words + named):
        return HUMAN_FILES
    targets = words + named
    if exe in COPY_VERBS:  # the source of a copy is read, not written
        first = exe == "rsync" or exe in GNU_COPIES and any(cluster(exe, a).endswith("t") for a in args)  # cp -rt x a
        targets = named or (words[:1] if first else []) + (words[1:] or ["."])  # a -t only adds the first word
        if exe in RENAME_VERBS:
            targets = targets + [posixpath.join(posixpath.dirname(s.replace("\\", "/")), t)
                                 for s in words[:1] for t in targets]
        if len(targets) * len(words) > PAIR_LIMIT:
            return HUMAN_BUDGET
        if copy_config(exe, args, targets, words, bool(named), cwd):
            return HUMAN_CONFIG
    made = targets if exe in COPY_VERBS | LINK_VERBS else []  # what could become a folder with files in it
    if any(guard_config(t, cwd=cwd) for t in targets) or any(missing_folder(t, cwd) for t in made):
        return HUMAN_CONFIG
    if any(planted(t) for t in targets):
        return HUMAN_PROGRAMS
    names = tuple(sorted({""} | ({copied_name(exe, s) for s in words} if exe in COPY_VERBS else set())))
    return next(filter(None, (tool_only(t, cwd, names) for t in targets)), None)


def unquote(raw: str) -> str:
    """Shell word without its quotes: 'a'"b"c -> abc; bash's $'a' and $"a" are quotes too."""
    return re.sub(r"\$?\"((?:\\.|[^\"\\])*)\"|\$?'([^']*)'", lambda m: m[1] if m[1] is not None else m[2], raw)


def redirect_targets(raw: list[str]) -> list[str]:
    """Targets of unquoted output redirects (>, >>, >|, &>, n>) in the raw words of one command."""
    out = []
    for i, t in enumerate(raw):
        quote, j = "", 0
        while j < len(t):
            ch = t[j]
            if quote:
                if ch == quote:
                    quote = ""
                elif ch == "\\" and quote == '"':
                    j += 1
            elif ch in "\"'":
                quote = ch
            elif ch == ">":
                k = j + 1
                while k < len(t) and t[k] in ">|&":
                    k += 1
                rest = t[k:]
                out.append(unquote(rest if rest else (raw[i + 1] if i + 1 < len(raw) else "")).strip())
                j = k
                continue
            j += 1
    return out


def substitutions(command: str) -> list[str]:
    """Bodies of $(...) and `...` outside single quotes (the shell runs them, also inside double quotes)."""
    out, i, quote = [], 0, ""
    while i < len(command):
        ch = command[i]
        if quote == "'":
            if ch == "'":
                quote = ""
        elif ch == "\\":
            i += 1
        elif ch == "'" and quote != '"':
            quote = "'"
        elif ch == '"':
            quote = "" if quote == '"' else '"'
        elif command.startswith("$(", i):
            level, j = 1, i + 2
            while j < len(command) and level:
                level += {"(": 1, ")": -1}.get(command[j], 0)
                j += 1
            out.append(command[i + 2:j - 1 if not level else j])
            i = j
            continue
        elif ch == "`":
            j = command.find("`", i + 1)
            j = len(command) if j == -1 else j
            out.append(command[i + 1:j])
            i = j + 1
            continue
        i += 1
    return out


def lex(command: str) -> list[str]:
    """TOKEN.findall(command) in linear time. TOKEN tries a " that nothing closes up to the place where the try stops
    (the end, or a backslash before a line break), and then every later " up to that place again: 20 s for 32 KB of
    escaped quotes, longer than a harness waits for its hook. Here that place is kept (dead): a " before it is
    escaped inside the earlier try, so nothing closes it either, and it ends the word like white space, as in TOKEN."""
    found, start, pos, dead = [], 0, 0, 0  # start: where the word that is being read began
    while pos < len(command):
        part = WORD_PART.match(command, pos)
        end = part.end() if part else pos
        if not part and command[pos] == '"' and pos >= dead:
            stop = QUOTED.match(command, pos).end()
            if command.startswith('"', stop):
                end = stop + 1  # a closed "..." belongs to the word
            else:
                dead = stop
        if end == pos:  # white space, an operator, or a quote that nothing closes: the word ends
            if pos > start:
                found.append(command[start:pos])
            operator = OPERATOR.match(command, pos)
            if operator:
                found.append(operator[0])
            end = start = operator.end() if operator else pos + 1
        pos = end
    return found + [command[start:]] if pos > start else found


def bash_quotes(command: str) -> str:
    """command as bash reads a backslash before a quote, spelled for the parser here, which opens a quoted stretch
    at every quote. Outside quotes bash takes \\' and \\" as that character, so both commands of echo \\' ; rm x ;
    echo \\' run: they are written "'" and '"'. A $ right before one is written '$', or the parser here would read
    $"..." or $'...'. Inside $'...' a \\' does not end the stretch: it is written '"'"'. PowerShell opens a quoted
    stretch at such a quote, so check_command reads the command as written too."""
    def spell(m: re.Match) -> str:
        if m[1]:
            return "\"'\"" if m[1] == "'" else "'\"'"
        if m[2]:
            return "'$'"
        if not m[3]:
            return m[0]
        inner = re.sub(r"\\.", lambda e: "'\"'\"'" if e[0] == "\\'" else e[0], m[4], flags=re.S)
        return m[3] + inner + m[0][len(m[3]) + len(m[4]):]

    return BASH_QUOTE.sub(spell, command) if "\\" in command else command


def bash_reading(command: str, cases: bool = False) -> str:
    """command as bash reads it, spelled for the parser here, which knows '...' and "..." and no backslash outside
    them. Every escaped character and every piece of text inside "..." or ${...} is written '...' (quoted), so
    git pu\\sh is git pu's'h; a backslash before a line break is dropped with the break and a comment with its
    text; $'...' is written as the characters it stands for (ansi_c). $(, `, and ${ inside "..." are read as bash
    reads them there: code, with quotes of its own, so the quotes of "$(echo "'")" pair as bash pairs them. What `
    holds is read after bash's first pass over its backslashes. A path loses its backslashes here, so
    check_command reads the command as written and with bash_quotes too (readings). With cases, the patterns of
    a case statement are read as bash 4 and later read them (case_piece): their ) closes nothing."""
    out, opened, word, i = [], [], False, 0  # opened: the " ( $( <( ${ that nothing closed yet; word: inside a word
    first, known = True, {}  # with cases: a command may start here; what arithmetic() found
    while i < len(command):
        top = opened[-1] if opened else ""
        m = (BASH_TEXT if top == '"' else BASH_CODE).match(command, i)
        kind, piece, i = m.lastgroup, m[0], m.end()
        if kind == "hash" and not word and "{" not in top:  # a comment: gone up to the end of its line
            end = command.find("\n", i)
            kind, i = "gone", len(command) if end < 0 else end
        if kind == "gone":
            continue
        if kind == "plain":
            piece = piece.replace("\\\n", "")
        elif cases and piece == "(" and (word or top in NO_COMMANDS or arithmetic(command, i - 1, known)):
            kind = "math"  # an array, the () of a function, arithmetic: no command list
        if cases:
            whole = kind == "plain" and not word and not command[i:i + 1].strip(" \t\n;|&()<>")
            empty = kind == "close" and out[-1:] == ["("] and command[i - 3:i - 2] not in ("=", "(")  # f()
            first, new = case_piece(opened, first, "word" if whole else "header" if empty else kind, piece)
            kind, piece, top = kind if new == piece else "blank", new, opened[-1] if opened else ""
        word = kind not in ("blank", "open", "math")
        if kind == "text":
            piece = "''"
            opened.pop() if top == '"' else opened.append('"')
        elif kind == "math":
            opened.append("((")
        elif kind == "open":  # ${ holds text inside "..." (q{) and words elsewhere ({)
            opened.append(piece[0] if piece != "${" else "q{" if top in ('"', "q{") else "{")
        elif kind == "close" and top and ("{" in top) == (piece == "}"):
            word = opened.pop() not in ("(", "((")
        elif kind == "close":  # a ) or } that closes nothing
            word, piece = piece == "}", quoted(piece) if top == "q{" else piece
        elif kind == "ansi":
            piece = quoted(ansi_c(m["body"]))
        elif kind == "single" and (len(piece) < 2 or piece[-1] != "'"):
            piece += "'"  # nothing closes it: it ends where what holds it ends (a `...`)
        elif kind == "tick":  # inside "..." bash also takes the backslash off a "
            body = re.sub(r'\\([\\$`"])' if top in ('"', "q{") else r"\\([\\$`])", r"\1", m["run"])
            piece = "`" + bash_reading(body, cases) + "`"
        elif kind in ("esc", "dollar") or kind != "single" and top in ('"', "q{"):
            piece = quoted(piece[1:] if kind == "esc" and len(piece) > 1 else piece)
        out.append(piece)
    return "".join(out)


def case_piece(opened: list[str], first: bool | str, kind: str, piece: str) -> tuple[bool | str, str]:
    """One piece for bash_reading when it reads case statements as bash 4 and later read them: the ) that ends a
    pattern closes nothing and is written ; and the ( before a pattern is not written, so case x in (x) y reads
    case x in x; y and "$(case x in x) echo "'";; esac)" stays one word. opened gets a mark (CASE_MARKS) for a
    case and for a [[ test that nothing ended yet; first says that a command may start here (in a pattern: that
    the pattern starts here; "time" or "coproc" right after that keyword). kind is the kind of the piece, word for
    a whole word outside quotes. Returns first after the piece, and the piece as it is written."""
    top = opened[-1] if opened else ""
    if kind == "close" and piece == ")" and top in CASE_MARKS and top != "in":  # nothing ended the statement
        while opened and opened[-1] in CASE_MARKS:
            opened.pop()
    elif top in NO_COMMANDS:
        if top == "[[" and kind == "word" and piece == "]]":
            opened.pop()
    elif kind == "blank" and (top == "name" or top == "body" and (";;" in piece or ";&" in piece)):
        opened[-1:] = ["in"] if top == "body" else []  # the next pattern; after function f its body starts
        return True, piece
    elif kind == "blank":  # a command may start after ; | & and a line break, not after a redirect
        starts = first or top != "in" and ("\n" in piece or not piece.isspace())
        return False if REDIRECT_END.search(piece) else starts, piece
    elif top in ("case", "function"):
        opened[-1] = "word" if top == "case" else "name"
    elif kind == "word" and first and piece in ("case", "[[", "function") and top != "in":
        opened.append(piece)
    elif kind == "word" and piece == "in" and top == "word":
        opened[-1] = "in"
        return True, piece
    elif kind == "word" and first and piece == "esac" and top in ("in", "body"):
        opened.pop()
    elif top == "in" and (kind == "open" and piece == "(" and first or kind == "close" and piece == ")"):
        opened[-1] = "in" if piece == "(" else "body"
        return True, "" if piece == "(" else ";"
    elif kind == "word" and first and top != "in" and piece in STARTERS:
        return piece if piece in ("time", "coproc") else True, piece
    elif kind == "word" and first == "time" and piece in ("-p", "--"):  # time -p -- <command>
        return first, piece
    elif first == "coproc" and kind != "blank" and piece != "(":  # coproc NAME <command>, also a quoted NAME
        opened.append("name")
    return kind == "header" or kind == "open" and piece != "${", piece


def arithmetic(command: str, start: int, known: dict[int, bool]) -> bool:
    """The (( or $(( of command whose second ( is at start is arithmetic and not two command lists: bash looks
    for the ) that closes that ( and reads arithmetic when it stands right before another ). The brackets up to
    that ) are paired as bash pairs them there (quotes count, comments and case patterns do not), once: known
    keeps the answer for every ( on the way, so the whole command is read once however deep it nests."""
    if command[start - 1:start] != "(":
        return False
    opened, i = [], start  # opened: what nothing closed yet, as (mark, place)
    while start not in known and i < len(command) and (opened or i == start):
        top = opened[-1][0] if opened else ""
        m = (BASH_TEXT if top == '"' else BASH_CODE).match(command, i)
        kind, piece, i = m.lastgroup, m[0], m.end()
        if kind == "text":
            opened.pop() if top == '"' else opened.append(('"', -1))
        elif kind == "open":
            opened.append(("{" if piece == "${" else "(", i - 1))
        elif kind == "close" and top and (top == "{") == (piece == "}"):
            place = opened.pop()[1]
            known[place] = command[place - 1:place + 1] == "((" and command[i - 1:i + 1] == "))"
    known.update((place, False) for _, place in opened)  # nothing closes them
    return known.get(start, False)


def readings(command: str) -> list[str]:
    """The texts a command is checked as, each once: as written, as bash reads a backslash before a quote
    (bash_quotes: a path keeps its backslashes), as bash reads it altogether (bash_reading), and, for a command
    with a case statement, as bash 4 and later read its patterns (bash 3 ends "$(" at the ) of a pattern); and as
    PowerShell reads a backtick before a line break (PS_CONTINUED): white space, so gh pr `<line break> merge is one
    command. A backtick before another character stays what it is for bash."""
    texts = [command, bash_quotes(command), bash_reading(command)]
    if "esac" in command.replace("\\\n", ""):
        texts.append(bash_reading(command, True))
    texts.append(PS_CONTINUED.sub(" ", command))
    return list(dict.fromkeys(texts))


def quoted(text: str) -> str:
    """text as one single-quoted stretch for the parser here; a ' in it is written "'" between two stretches."""
    return "'" + text.replace("'", "'\"'\"'") + "'"


def ansi_c(body: str) -> str:
    """What bash makes of body, the text between $' and its ': the escapes of ANSI_C as their characters, an
    unknown one as written, and nothing from the first NUL on (bash ends the word there)."""
    def char(m: re.Match) -> str:
        if m[5]:
            return "\x7f" if m[5] == "?" else chr(ord(m[5].upper()) & 31)
        if m[6]:
            return ANSI_NAMES.get(m[6], m[0])
        code = int(m[2], 8) if m[2] else int(m[1] or m[3] or m[4], 16)
        return chr(code) if code < 0x110000 else m[0]

    return ANSI_C.sub(char, body).split("\0")[0]


def gobble(toks: list[str], i: int, want: str) -> tuple[int, str]:
    """bash's brace_gobbler on the pieces of a word (BRACE_PIECE): the place of the first want ({, a comma, or })
    from toks[i] on that is outside inner braces, len(toks) when there is none. { and ${ open inner braces and }
    closes them. A } counts only after a comma or a sequence mark (..) outside inner braces; the second result is
    that mark, the comma when both came."""
    level, kind = 0, ""
    while i < len(toks):
        piece = toks[i]
        if piece == want and not level and (kind or want != "}"):
            break
        if piece in ("{", "${"):
            level += 1
        elif piece == "}" and level:
            level -= 1
        elif want == "}" and not level and (piece == "," or piece == ".." and not kind):
            kind = piece
        i += 1
    return i, kind


def sequence_start(text: str) -> bool:
    """bash 5.3's first look at text, what a { holds up to and with its } (valid_seqterm): it can be a sequence when
    it starts like a number or like a letter before a dot, and what follows its first .. is of the same kind."""
    rest = text.partition("..")[2]
    number, other = re.match(r"[+-]?[0-9]", text), re.match(r"[+-]?[0-9]", rest)
    letters = re.match(r"[A-Za-z]\.", text) and re.match(r"[A-Za-z][}.]", rest)
    return bool(number and other or not number and not other and letters)


def brace_group(toks: list[str], base: int, old: bool) -> tuple[int, int, str]:
    """The first brace group from toks[base] on that bash expands: (place of its {, place of its }, its mark from
    gobble); both places are len(toks) when there is none. As in bash, a { at toks[base] right before a } is text,
    and so is a { without a } after a comma or a .. of its own level. bash up to 5.2 (old) takes every other group.
    bash 5.3 leaves the { of a group without a comma that cannot be a sequence (sequence_start) as text and looks
    for a group again from the piece after it."""
    i, last = base, len(toks) - toks[::-1].index("}") if "}" in toks else 0  # no group opens after the last }
    while i < last:
        i = gobble(toks, i, "{")[0]
        if i < last and not (i == base and toks[i + 1] == "}"):
            j, kind = gobble(toks, i + 1, "}")
            if j < len(toks) and (old or kind == "," or sequence_start("".join(toks[i + 1:j + 1]))):
                return i, j, kind
        i += 1
    return len(toks), len(toks), ""


def sequence(text: str) -> list[str] | None:
    """The words of bash's {x..y} and {x..y..step} when text, what one pair of braces holds, is such a sequence:
    whole numbers (zero-padded as bash does when x or y has a leading zero) or single letters, counted from x to y;
    None when it is none. The step is not applied: every value in between is a word, which only adds words to
    check."""
    m = SEQUENCE.fullmatch(text)
    if not m or m[1].isalpha() != m[2].isalpha():
        return None
    letters = m[1].isalpha()
    first, last = (ord(m[1]), ord(m[2])) if letters else (int(m[1]), int(m[2]))
    if max(abs(first), abs(last)) >= 2 ** 63:  # more than bash counts with
        return None
    step = 1 if first <= last else -1
    width = max(len(m[1]), len(m[2])) if re.match(r"-?0.", m[1]) or re.match(r"-?0.", m[2]) else 0
    return [chr(v) if letters else str(v).zfill(width) for v in range(first, last + step, step)[:BRACE_LIMIT + 1]]


def expand(toks: list[str], old: bool) -> list[str]:
    """bash's brace_expand on the pieces of a word, as bash 5.3 does it or (old) as bash up to 5.2 does: the words
    the first brace group stands for, each followed by every word the rest of the pieces stands for. A group with a
    comma at its own level is a list: the words of all its items (expand again). Another group is a sequence
    (sequence); when it is none it stays as written, with the rest as it is when the word ends there. bash up to
    5.2 takes a group for a list when a comma is anywhere inside it and drops its braces ({a..{b,c}} is a..b a..c);
    bash 5.3 only with a comma at its own level. OverflowError above BRACE_LIMIT words."""
    out, base = [""], 0
    while base < len(toks):
        i, j, kind = brace_group(toks, base, old)
        if i == len(toks):
            break
        amble, text = toks[i + 1:j], "".join(toks[i + 1:j])
        if "," not in re.findall(r"\\.|,", text, re.S) if old else kind == "..":
            words = sequence(text) or ["{" + text + "}"]
            if words == ["{" + text + "}"] and j + 1 == len(toks):
                break
        else:
            words, start = [], 0
            while start <= len(amble):
                end = gobble(amble, start, ",")[0]
                words += expand(amble[start:end], old)
                start = end + 1
        if len(out) * len(words) > BRACE_LIMIT:
            raise OverflowError("brace list")
        out, base = [o + "".join(toks[base:i]) + w for o in out for w in words], j + 1
    return [o + "".join(toks[base:]) for o in out]


def braces(word: str, old: bool = False) -> list[str]:
    """The words bash makes of one raw word by brace expansion, in bash's order (expand): a{b,c}d is abd acd; lists
    nest and repeat ({a,b{c,d}}{e,f}), {1..3} and {a..c} count. Quoted or escaped text is not read, ${ opens braces
    that hold no list, and {a} stays as written. old: as bash up to 5.2 does, which differs around a ..; a command
    is read both ways (brace_readings). When the word has a { that no } closes, the words it makes with the missing
    } at its end come first: the tokenizer may have cut the word short. A word without a { that is read comes back
    alone. OverflowError when the word would make more than BRACE_LIMIT words or is longer than BRACE_LIMIT
    characters, which bounds the work on one word (the caller refuses)."""
    toks = BRACE_PIECE.findall(word) if "{" in word else []
    if "{" not in toks:
        return [word]
    if len(word) > BRACE_LIMIT:
        raise OverflowError("brace word")
    words, level = expand(toks, old), 0
    for piece in toks:
        level += 1 if piece in ("{", "${") else -1 if piece == "}" and level else 0
    if level and ("," in toks or ".." in toks):  # without a comma or a .. the missing } makes no group
        words = list(dict.fromkeys(expand(toks + ["}"] * level, old) + words))
    return words


def brace_readings(plain: list[str]) -> list[list[str]]:
    """plain, the output of lex(), with every brace list written out (braces): as bash 5.3 does and as bash up to
    5.2 does, which differ only for a word with a .. in it. Only the readings that differ from plain and from each
    other. OverflowError when the lists of one command add more than BRACE_LIMIT words."""
    new, old = [], []
    for word in plain:
        words = braces(word)
        new += words
        old += braces(word, old=True) if ".." in word else words
        if max(len(new), len(old)) > len(plain) + BRACE_LIMIT:
            raise OverflowError("brace lists")
    return [wide for wide in ([new] if new == old else [new, old]) if wide != plain]


def tokens(command: str) -> list[str]:
    return [t if t in SEPARATORS else unquote(t) for t in lex(command)]


def raw_segments(command: str) -> list[tuple[str, list[str]]]:
    """Commands as (separator before it, raw words with their quotes)."""
    return word_segments(lex(command))


def word_segments(words: list[str]) -> list[tuple[str, list[str]]]:
    """The commands that words, the output of lex() or of braces(), make up: (separator before it, raw words). A pipe
    stays the separator over a & (|&, and PowerShell's | & x) and a line break behind it; an opening bracket keeps the
    separator before it, also behind if, then, do, ..., but not a line break: there it may open a list of names."""
    segs: list[tuple[str, list[str]]] = []
    cur: list[str] = []
    sep = ""
    for t in words:
        if t == "|" and cur and cur[-1].endswith(">"):  # the >| redirect, not a pipe
            cur[-1] += "|"
            continue
        if t in SEPARATORS:
            if cur:
                segs.append((sep, cur))
            cur, sep = [], "|" if sep == "|" and not cur else t
            continue
        if t[:1] in ("(", "{") or t.startswith("$("):  # an unquoted subshell or substitution starts a command
            if cur:
                segs.append((sep, cur))
            cur, sep = [], sep if sep != "\n" and STARTERS.issuperset(cur) else ""
            t = t.lstrip("($`{")
        if t[-1:] in (")", "}"):
            t = t.rstrip(")`}")
        if t:
            cur.append(t)
    if cur:
        segs.append((sep, cur))
    return segs


def group_pieces(word: str, braces: bool) -> list[str]:
    """word cut at the brackets it does not close itself (BRACKET, or PAREN when braces are text): the text before
    a ) or }, then ")"; the text before a ( or { with GROUP after it, then "("; the rest. So x).Name is x, ")",
    .Name and $x=(rm is $x=(), "(", rm, while {a,b}, $(pwd)/x, and f() stay one word."""
    opened, cuts = [], []  # places of the ( and { that are open, of the ) and } that close nothing in this word
    if not any(mark in word for mark in ("(){}" if braces else "()")):
        return [word]
    for m in (BRACKET if braces else PAREN).finditer(word):
        if m[1] and m[1] in "({":
            opened.append(m.start())
        elif m[1]:
            opened.pop() if opened else cuts.append(m.start())
    out, last = [], 0
    for cut in cuts + opened:
        out += [word[last:cut], ")"] if word[cut] in ")}" else [word[last:cut] + GROUP, "("]
        last = cut + 1
    return out + [word[last:]]


def redirect_words(words: list[str]) -> list[str]:
    """words, the output of lex(), with the & and | of a redirect back in its word: lex() cuts 2>&1, x>|y, and
    &>x at them, and the & would end the command there."""
    out: list[str] = []
    for t in words:
        if out and (t in ("&", "|") and out[-1][-1:] in ("<", ">") or t[:1] == ">" and out[-1] == "&"):
            out[-1] += t
        else:
            out.append(t)
    return out


def nested(words: list[str], braces: bool) -> list[tuple[str, list[str]]]:
    """The commands that words, the output of lex() or of braces(), make up when every group is a command list of
    its own: a ( anywhere in a word ($(, <(), with braces also a {, and a ` open one, their closing mark ends it,
    and the command that holds it gets one word for it (GROUP) and the words after it. So rm $(echo x) y names y,
    and in {Remove-Item x}.Invoke() the x is an operand of Remove-Item. A ) that closes nothing starts a command
    (case x in a) rm y). The commands of the groups come first, each list in its order (a pipe keeps its
    neighbour); a command of GROUP words alone is left out."""
    done: list[tuple[str, list[str]]] = []
    levels: list[list[tuple[str, list[str]]]] = [[("", [])]]  # the command lists that are open, the outermost first
    ticks, inside = [False], False  # per list: a ` opened it; inside: one of the open lists is such a list
    for t in redirect_words(words):
        if t in SEPARATORS and t != "`":
            levels[-1].append((t, []))
            continue
        if t == "`" and inside:  # the second ` closes the first and every group still open after it
            while inside:
                done += levels.pop()
                inside = not ticks.pop()
            continue
        for piece in [GROUP, "("] if t == "`" else group_pieces(t, braces):
            if piece == "(":
                levels.append([("", [])])
                ticks.append(t == "`")
                inside = inside or t == "`"
            elif piece == ")" and len(levels) > 1 and not ticks[-1]:
                done += levels.pop()
                ticks.pop()
            elif piece == ")":
                levels[-1].append(("", []))
            elif piece:
                levels[-1][-1][1].append(piece)
    while levels:
        done += levels.pop()
    return [(sep, raw) for sep, raw in done if any(word != GROUP for word in raw)]


def plain_words(raw: list[str]) -> list[str]:
    """raw, the raw words of one command, without its redirects: the operator (>, >>, <, <<<, >&, <<-, glued to a
    word or not), a file descriptor, &, or {name} right before it (2>, &>, {fd}>), and its target, which is the
    rest of the word or the next word; after >& and <& a dash alone is the target (>&-git runs git). So
    rm x>/dev/null names x, and 2>/dev/null git push and >- git push are git push."""
    out, last = [], ""  # last: the operator whose target comes next
    for word in raw:
        pieces = REDIRECT_PIECE.findall(word) if "<" in word or ">" in word else [(word, "")]
        for n, (text, mark) in enumerate(pieces):
            if last[-1:] == "&" and text[:1] == "-":  # >&- closes a descriptor: the rest of the word is a word
                text, last = text[1:], ""
            fd = text.isdigit() or text == "&" or bool(NAMED_FD.fullmatch(text))
            if mark or last:
                last = mark
            elif text and not (fd and n + 1 < len(pieces)):  # a descriptor stands right before its operator
                out.append(text)
    return out


def wrapped(seg: list[str]) -> list[list[str]]:
    """seg, the words of one command behind its wrappers (strip_wrappers), read every way when options follow a
    wrapper (sudo -u root, env -i, nice -n 5, xargs -0): the first word after them is the command or the value of
    the last option, so the command is read from that word and from the one after it; each of the two may be a
    wrapper again. No table of options with a value is kept. The command is also read behind an assignment
    that strip_wrappers keeps (ASSIGNED: x+=1, x[0]=1). OverflowError above WRAPPED_LIMIT readings."""
    out, todo, seen = [], [seg], set()
    while todo:
        seg = todo.pop()
        if len(seg) in seen:  # every reading is the end of seg from some word on
            continue
        seen.add(len(seg))
        if len(seen) > WRAPPED_LIMIT:
            raise OverflowError("wrapper options")
        if seg and seg[0].startswith("-"):
            n = next((k for k, w in enumerate(seg) if not w.startswith("-")), len(seg))
            todo += [strip_wrappers(seg[n + 1:]), strip_wrappers(seg[n:])]
        elif seg:
            out.append(seg)
            if ASSIGNED.match(seg[0]):
                todo.append(strip_wrappers(seg[1:]))
    return out


def spaced(raw: list[str]) -> list[str]:
    """raw, the raw words of one command, with every assignment operator of PowerShell as a word of its own
    (PS_GLUED): $r=gh, $r+=gh, [int]$r=gh, and $r =gh are $r = gh, and $a=$b=gh is $a = $b = gh, as PowerShell reads
    them. A word is cut where it starts with the operator or with a variable ($r, [int]$r), and again behind each
    cut: A=1, --flag=x, [a]=1, and "$a=1" stay one word."""
    out: list[str] = []
    for word in raw:
        at, cut = 0, PS_GLUED.match(word) if "=" in word else None
        while cut:
            out += [part for part in cut.groups() if part]
            at, cut = cut.end(), PS_GLUED.match(word, cut.end())
        if at < len(word) or not at:
            out.append(word[at:])
    return out


def block_end(words: list[str], start: int) -> int:
    """The place in words, raw words of one command, of the first } behind start that closes a block opened before
    start, else their number: a word that ends with { opens a block, the word } closes one. PowerShell ends a
    statement there; in the reading that takes braces as text the } would be one more argument."""
    if "}" not in words[start:]:  # most commands: no loop over their words for every lead word
        return len(words)
    depth = 0
    for n in range(start, len(words)):
        depth += words[n].endswith("{") - (words[n] == "}")
        if depth < 0:
            return n
    return len(words)


def behind(raw: list[str], empty: str = "") -> list[list[str]]:
    """The words, without their quotes, behind each lead word of PowerShell in raw, the raw words of one command: what
    $r = gh pr merge 3, $a = $b = gh pr merge 3, and foreach ($l in gh pr merge 3) run. A lead word is an assignment
    operator (PS_LEADS) that is not the first word; its target is not parsed, any words may stand before it. And the
    in of foreach: the second word, behind a variable (bash's for f in a b and case $x in a are not that). A lead
    word in quotes is text, and what follows one is text when it starts with a quote ($r = 'gh' is a string). The
    words end where the block that holds them does (block_end): if ($c) { $r = git push origin x } pushes x. empty:
    as in commands. OverflowError above WRAPPED_LIMIT operators: each gives at least one more reading."""
    words = spaced(raw)
    leads = [k for k, word in enumerate(words) if k and word in PS_LEADS]
    if len(leads) > WRAPPED_LIMIT:
        raise OverflowError("lead words")
    if len(words) > 2 and words[1].lower() == "in" and words[0].startswith("$"):
        leads.insert(0, 1)
    leads = [k for k in leads if k + 1 < len(words) and not words[k + 1].startswith(("'", '"'))]
    plain = [unquote(word) or empty for word in words] if leads else []
    return [[word for word in plain[k + 1:block_end(words, k + 1)] if word] for k in leads]


def commands(raw: list[str], empty: str = "") -> list[list[str]]:
    """The commands that raw, the raw words of one command, may run, each once: as before (the words without their
    quotes and wrappers), the words without redirects (plain_words) behind every wrapper and its options (wrapped),
    and the same for what stands behind a lead word of PowerShell (behind). empty: the word that stands for an
    empty argument ("" or ''); without it such an argument is dropped, as before. OverflowError: see wrapped and
    behind, and above WRAPPED_LIMIT readings behind the lead words together."""
    def words(some: list[str]) -> list[str]:
        return [w or empty for w in map(unquote, some) if w or empty]

    first, plain = strip_wrappers(words(raw)), plain_words(raw)
    rest = first if plain == raw else strip_wrappers(words(plain))
    tails: list[list[str]] = []
    for tail in behind(plain, empty):
        tails += wrapped(strip_wrappers(tail))
        if len(tails) > WRAPPED_LIMIT:
            raise OverflowError("lead words")
    return [list(seg) for seg in dict.fromkeys(map(tuple, [first] + wrapped(rest) + tails)) if seg]


def segments(command: str) -> list[list[str]]:
    return [s for s in ([unquote(t) for t in raw if unquote(t)] for _, raw in raw_segments(command)) if s]


TIMEOUT_VALUE_FLAGS = {"-s", "--signal", "-k", "--kill-after"}
RUNNER_VALUE_FLAGS = {"--with", "--python", "-p", "--project", "--directory", "--env-file", "--from", "--package",
                      "--spec", "-w", "--with-requirements"}
RUNNERS = {("uv", "run"), ("poetry", "run"), ("pipx", "run"), ("pnpm", "dlx"), ("pnpm", "exec"), ("npm", "exec"),
           ("bun", "x"), ("hatch", "run"), ("pdm", "run")}
SINGLE_RUNNERS = {"npx", "bunx", "pnpx", "uvx"}


def name_of(word: str) -> str:
    return PurePosixPath(word.replace("\\", "/")).name.lower()


def planted(word: str) -> bool:
    """A path whose file name is a planted program; Windows drops trailing dots and spaces and an :$DATA stream."""
    return bool(PLANTED_PROGRAM.match(name_of(word).split(":")[0].rstrip(". ")))


def config_form(path: str) -> str:
    """path the way Windows opens it: / separators, no . or .. steps, no trailing dots or spaces and no :stream on
    any segment (.claude./x and .claude::$INDEX_ALLOCATION/x are .claude/x); $PROFILE in every spelling."""
    path = re.sub(r"\$\{?(?:\w+:)?profile\}?", "$profile", path, flags=re.I)
    parts = [p if p in (".", "..") else p.split(":")[0].rstrip(". ") for p in re.split(r"[\\/]+", path)]
    return posixpath.normpath("/".join(parts)) if path else ""


@functools.lru_cache(maxsize=None)
def path_forms(path: str, cwd: str | None = None) -> tuple[str, ...]:
    """The spellings of path that count (config_form each): as written and, with cwd, read from there, as written
    and resolved (8.3 names like CLAUDE~1, symlinks, junctions), except network paths: their lookup could outlast
    the hook. bash drops an unquoted backslash, so a path that has one also counts without its backslashes.
    Cached: one lookup per distinct word and working folder."""
    forms = []
    for spelling in dict.fromkeys([path, path.replace("\\", "")]):
        forms.append(config_form(spelling))
        full = Path(cwd or ".", os.path.expanduser(os.path.expandvars(spelling)))
        if cwd and spelling and not re.match(r"[\\/]{2}", str(full)):
            forms.append(config_form(full.as_posix()))
            try:
                forms.append(config_form(str(full.resolve())))
            except (OSError, ValueError, RuntimeError):
                pass
    return tuple(dict.fromkeys(forms))


def config_match(form: str, folders: bool = False, anywhere: bool = True) -> bool:
    """form (one of path_forms) is a GUARD_CONFIG file or, with folders=True, a GUARD_FOLDERS folder (a last segment
    that is not one plain name, WILD_NAME, stands for its folder): at its end, or with anywhere=False (a path relative
    to a checkout) only from its start, so a scratch copy below .sdlc/runs/ is not one."""
    head, _, name = form.rpartition("/")
    wild = bool(WILD_NAME.search(name))
    m = GUARD_CONFIG.search(form) or ((folders or wild) and GUARD_FOLDERS.search(head if wild else form))
    return bool(m) and (anywhere or m.start() == 0)


def guard_config(path: str, anywhere: bool = True, cwd: str | None = None, folders: bool = False) -> bool:
    """path is harness configuration (config_match) in one of its spellings (path_forms)."""
    return any(config_match(form, folders, anywhere) for form in path_forms(path, cwd))


@functools.lru_cache(maxsize=None)
def missing_folder(path: str, cwd: str | None) -> bool:
    """path names a harness folder (GUARD_FOLDERS) that is not on disk, read from cwd: cp -r, mv, Copy-Item -Recurse,
    or a link with that destination makes the source the folder, its settings and hooks included (into a folder that
    exists they only put the source). One lookup per such word; without cwd nothing is looked up."""
    full = Path(cwd or ".", os.path.expanduser(os.path.expandvars(path)).replace("\\", "/"))
    return bool(cwd) and any(GUARD_FOLDERS.search(form) for form in path_forms(path, cwd)) and not full.is_dir()


def strip_wrappers(seg: list[str]) -> list[str]:
    """Drop wrappers that run another command: sudo, env, timeout 60, uv run, npx, poetry run, python run_capture.py
    --id x --, ..., and PowerShell's return, throw, and exit (PS_KEYWORDS), which run the command behind them."""
    i = 0
    while i < len(seg):
        t, name = seg[i], name_of(seg[i])
        nxt = name_of(seg[i + 1]) if i + 1 < len(seg) else ""
        if t in WRAPPERS or t.lower() in PS_KEYWORDS or re.match(r"^\$?[A-Za-z_][A-Za-z0-9_:]*=", t):
            i += 1
        elif name in ("timeout", "timeout.exe"):
            i += 1
            while i < len(seg) and seg[i].startswith("-"):
                i += 2 if seg[i] in TIMEOUT_VALUE_FLAGS else 1
            i += 1  # the duration
        elif name in SINGLE_RUNNERS or (name, nxt) in RUNNERS:
            i += 1 if name in SINGLE_RUNNERS else 2
            while i < len(seg) and seg[i].startswith("-"):
                i += 1 if seg[i] == "--" else 2 if seg[i] in RUNNER_VALUE_FLAGS else 1
                if seg[i - 1] == "--":
                    break
        elif behind := captured(seg[i:]):
            i = len(seg) - len(behind)
        else:
            break
    return seg[i:]


def captured(seg: list[str]) -> list[str]:
    """The command that run_capture.py runs when seg starts it: the words behind its first --, which it hands on as they
    are. The file may be in any folder, run directly or by python, also as a module; no other factory tool runs a
    command from its arguments. Nothing when a redirect stands among its options, which never hold a < or > themselves:
    the reading without redirects (commands) has the command then, also for git's rules (check_raw)."""
    program, rest = python_target(seg[1:])[1:] if PYTHON.match(name_of(seg[0])) else (seg[0], seg[1:])
    n = rest.index("--") if "--" in rest and tool_name(program) == "run_capture" else len(rest)
    return [] if any("<" in word or ">" in word for word in rest[:n]) else rest[n + 1:]


def current_branch(cwd: str | None) -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd or None, capture_output=True,
                              text=True, timeout=5, check=False).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def ref_name(ref: str) -> str:
    for prefix in ("refs/heads/", "refs/tags/", "heads/", "tags/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


# Configuration that changes where git push sends what, or adds a file that can: git reads it from -c and
# --config-env, from git config, and from the GIT_CONFIG* variables of the environment. push.autoSetupRemote only
# sets the upstream; GIT_CONFIG_GLOBAL=/dev/null and GIT_CONFIG_SYSTEM=/dev/null only take configuration away.
PUSH_KEY = r"(?:push\.(?!autosetupremote\Z)|remote\.|branch\.|url\.|include\.path$|includeif\..+\.path$)"
PUSH_CONFIG = re.compile(r"(?i)^" + PUSH_KEY)
PUSH_CONFIG_KEY = re.compile(r"(?i)^(?:push\.(?!autosetupremote\Z).+|remote\.pushdefault"
                             r"|remote\..+\.(?:push|pushurl|mirror)|branch\..+\.(?:pushremote|remote|merge)"
                             r"|url\..+\.pushinsteadof|include\.path|includeif\..+\.path)$")
GIT_CONFIG_ENV = re.compile(r"(?i)^(?:GIT_CONFIG(?:_GLOBAL|_SYSTEM)?(?:(?:\+|\?\?)=|=(?!/dev/null\Z))"
                            r"|GIT_CONFIG_KEY_\d+(?:\+|\?\?)?=(?:core\.hookspath|" + PUSH_KEY + ")"
                            r"|GIT_CONFIG_PARAMETERS(?:\+|\?\?)?=.*\b(?:push|remote|branch|url|include"
                            r"|includeif|core\.hookspath)\.?)")
ENV_PLACE = r"(?:-[a-z]+:)?(?:(?:microsoft\.powershell\.core\\)?environment::|env:[\\/]?)"  # PowerShell: env:X
SET_ITEM_GIT_CONFIG = re.compile(r"(?i)^" + ENV_PLACE + "GIT_CONFIG")
GIT_CONFIG_WORD = re.compile(r"(?i)^" + ENV_PLACE + "?GIT_CONFIG")
GIT_CONFIG_NAME = re.compile(r"(?i)^" + ENV_PLACE + r"?GIT_CONFIG(?:_GLOBAL|_SYSTEM|_COUNT|_PARAMETERS|_KEY_\d+"
                             r"|_VALUE_\d+)?$")
ENV_PROVIDER = re.compile(r"(?i)^(?:-[a-z]+:)?(?:(?:microsoft\.powershell\.core\\)?environment::|env:)")
ENV_SET = re.compile(r"(?is)^(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?:\+|\?\?)?=(?P<value>.*)\Z")
PS_ENV = re.compile(r"(?i)^\$\{env:([^}]*)\}?|^\$?env:")
ASSIGN_OPS = ("=", "+=", "??=")
ASSIGN_START = re.compile(r"(?:\+|\?\?)?=")
ENV_ITEM_VERBS = {"set-item", "si", "new-item", "ni", "set-content", "sc", "add-content", "ac",
                  "clear-item", "cli", "set-variable", "sv", "new-variable", "nv"}
ENV_COPY_VERBS = {"copy-item", "cpi", "copy", "cp", "rename-item", "rni", "ren", "rename", "move-item", "mi",
                  "move", "mv"}
SET_ENV_VAR = re.compile(r"(?i)SetEnvironmentVariable\b.*\bGIT_CONFIG")
CONFIG_READ_FLAGS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l", "--unset",
                     "--unset-all", "--remove-section", "--rename-section"}
PUSH_REASON = ("git takes no push, remote, branch, url, or include configuration from the command line or the "
               "environment, and no hooks path from the environment; push an explicit work branch (git push -u "
               "origin feature/...)")


def env_word(word: str) -> str:
    """word without its PowerShell environment prefix: ${env:X} -> X, $env:X=1 -> X=1, env:X -> X; other words
    as they are. The closing brace may be missing: the readings cut a } off the end of a word."""
    return PS_ENV.sub(lambda m: m[1] or "", word, count=1)


def env_sets_config(text: str) -> bool:
    """text, NAME=VALUE (also += and ??=), sets configuration for git push: GIT_CONFIG_ENV matches, or NAME is
    a GIT_CONFIG variable (GIT_CONFIG_NAME) and VALUE is empty or made at run time (it starts with $, (, @, or a
    backtick), so the guard cannot read it (fail closed: GIT_CONFIG_KEY_0=$K)."""
    m = ENV_SET.match(text)
    return bool(GIT_CONFIG_ENV.match(text)
                or m and GIT_CONFIG_NAME.match(m["name"]) and (m["value"] == "" or m["value"][0] in "$(@`"))


def env_assignments(words: list[str]) -> list[str]:
    """NAME<op>VALUE for the PowerShell assignments written with a space after the name: three words ($env:X = v,
    $env:X += v, $env:X ??= v), two with the operator glued to the value ($env:X ='v'), or the name and the operator
    alone when no word follows (the readings start a new command at ( and $(, so in $env:X = (Join-Path a b) the
    value counts as empty: unknown). The name goes through env_word()."""
    out = []
    for name, op, value in zip(words, words[1:], words[2:] + [""]):
        if op in ASSIGN_OPS:
            out.append(env_word(name) + op + value)
        elif ASSIGN_START.match(op):
            out.append(env_word(name) + op)
    return out


def sets_git_config(words: list[str]) -> bool:
    """words, the words of one command without their quotes (wrappers and assignments before the name included),
    set a GIT_CONFIG* variable that can carry configuration for git push: an assignment in any word (X=v, $env:X=v,
    env X=v, export X=v) or over several words (env_assignments), a PowerShell cmdlet that sets, copies, renames,
    or moves an item of the environment provider (Set-Item env:X, Copy-Item env:A env:X, sl env:; si X v), or
    [Environment]::SetEnvironmentVariable."""
    seg = strip_wrappers(words)
    verb = name_of(seg[0]) if seg else ""
    named = any(GIT_CONFIG_NAME.match(w) for w in words)
    return bool(any(env_sets_config(env_word(w)) for w in words)
                or any(env_sets_config(a) for a in env_assignments(words))
                or words and GIT_CONFIG_NAME.match(words[0])
                or verb in ENV_ITEM_VERBS and any(SET_ITEM_GIT_CONFIG.match(w) for w in words)
                or verb in ENV_COPY_VERBS and any(ENV_PROVIDER.match(w) for w in words)
                and any(GIT_CONFIG_WORD.match(w) for w in words)
                or verb in ENV_ITEM_VERBS | ENV_COPY_VERBS and named
                or SET_ENV_VAR.search(" ".join(words)))


def check_git_config(rest: list[str]) -> str | None:
    """git config that stores configuration for git push (PUSH_CONFIG_KEY with a value, --add, or --replace-all);
    reading and unsetting stay allowed; rest are the words after config."""
    if CONFIG_READ_FLAGS & set(rest) or rest[:1] in (["get"], ["list"], ["unset"], ["remove-section"],
                                                      ["rename-section"]):
        return None
    for i, a in enumerate(rest):
        if PUSH_CONFIG_KEY.match(a):
            stores = any(not w.startswith("-") for w in rest[i + 1:]) or {"--add", "--replace-all"} & set(rest)
            return PUSH_REASON if stores else None
    return None


def check_git_paths(sub: str, rest: list[str], cwd: str | None) -> str | None:
    """git mv and git rm move and delete files like mv and rm. Pathspec magic (:(top)x, :/x) is dropped. git's * also
    matches /, so git rm with a wildcard in the first segment reaches every folder and is refused, and a later
    wildcard also counts for the folder it stands in (sdlc/*/hook.sh is checked as sdlc/* too: the path up to the end
    of its first segment with a wildcard, cut by a match from the start, which stays linear on a run of wildcards)."""
    paths = [PATHSPEC_MAGIC.sub("", a) for a in rest]
    if sub == "mv":
        return check_writes("mv", paths, cwd)
    forms = [config_form(p) for p in paths if not p.startswith("-")]
    if any(re.match(r"[^/]*[*?[]", f) for f in forms):
        return GIT_WILDCARD
    cut = [m[0] if (m := re.match(r"[^*?[]*[*?[][^/]*", f)) else f for f in forms]
    return check_config("rm", paths + cut, cwd)


def check_git(args: list[str], cwd: str | None) -> str | None:
    i, base, keys = 0, cwd, []  # base: where git mv and git rm read their paths from; keys: of -c, --config-env
    while i < len(args) and args[i].startswith("-"):
        if args[i] in GIT_GLOBAL_WITH_VALUE:
            if args[i] == "-c" and i + 1 < len(args) and args[i + 1].lower().startswith("core.hookspath"):
                return "git hooks stay at sdlc/hooks"
            if args[i] in ("-c", "--config-env") and i + 1 < len(args):
                keys.append(args[i + 1].partition("=")[0])
            if args[i] == "-C" and i + 1 < len(args):
                base = os.path.join(base or "", os.path.expanduser(args[i + 1]))
            i += 1
        elif args[i].startswith("--config-env="):
            keys.append(args[i].split("=")[1])
        i += 1
    if i >= len(args):
        return None
    sub, rest = args[i], args[i + 1:]
    flags = [a for a in rest if a.startswith("-")]
    plain = [a for a in rest if not a.startswith("-")]
    if "--no-verify" in flags or (sub == "commit" and "-n" in flags):
        return "skipping git hooks (--no-verify) is not allowed"
    if sub in ("mv", "rm"):
        return check_git_paths(sub, rest, base)
    if sub == "tag":
        if not {"-d", "--delete", "-l", "--list"} & set(flags) and plain and RELEASE_TAG.match(plain[0]):
            return "release tags v* are created only by the 'release-tag' workflow (sdlc/standards/git.md)"
        if {"-d", "--delete", "-f", "--force"} & set(flags):
            return "tags never move or disappear"
        return None
    if sub == "config":
        return check_git_config(rest)
    if sub == "credential" and "fill" in rest or sub.startswith("credential-") and "get" in rest:
        return TOKEN_REASON  # git credential fill and git credential-<helper> get print the stored token
    if sub != "push":
        return None
    if any(PUSH_CONFIG.match(k) for k in keys):
        return PUSH_REASON
    if {"--mirror", "--all", "--tags", "--prune"} & set(flags):
        return "push explicit work branches only (no --all, --mirror, --tags, --prune)"
    if {"--delete", "-d"} & set(flags):
        return "deleting remote branches needs a human"
    lease = any(f.startswith("--force-with-lease") for f in flags)
    force = bool({"--force", "-f"} & set(flags)) or any(f.startswith("--force-if-includes") for f in flags)
    if force and not lease:
        return "plain force-push is not allowed; use --force-with-lease on your own work branch"
    refspecs = plain[1:] if plain else []
    if not refspecs:
        refspecs = [current_branch(cwd) or "HEAD"]
    for spec in refspecs:
        plus = spec.startswith("+")
        spec = spec.lstrip("+")
        if spec.startswith(":"):
            return "deleting remote branches needs a human"
        src, _, dst = spec.partition(":")
        target = ref_name(dst or src)
        if target == "HEAD":
            target = current_branch(cwd)
        if RELEASE_TAG.match(target) or (dst or src).startswith("refs/tags/v"):
            return "release tags v* are created only by the 'release-tag' workflow"
        if PROTECTED_BRANCH.match(target):
            return f"pushing to '{target}' is not allowed; every change reaches main and release/* through a PR"
        if (plus or lease) and not WORK_BRANCH.match(target):
            return "force-with-lease is allowed only on your own work branch (feature/, fix/, hotfix/, backport/)"
    return None


# gh (cobra) takes flags anywhere, so the command words are found the way gh finds them (gh_command_words).
GH_GROUP_ALIASES = {"rs": "ruleset"}  # cobra aliases of guarded gh commands
GH_ACTION_ALIASES = {("secret", "remove"): "delete", ("variable", "remove"): "delete", ("release", "new"): "create"}
EMPTY_WORD = "''"  # an empty argument ("" or '') kept as a word for gh: cobra takes it as the value of a flag
# gh api is read as the request it sends (gh_api_request), so what the rules refuse as a gh command is refused through
# the API too (check_gh_api).
GH_API_OPTIONS = {"-X": "method", "--method": "method", "-f": "text", "--raw-field": "text", "-F": "field",
                  "--field": "field", "--input": "input"}  # the options of gh api that the rules read
GH_API_VALUE_FLAGS = {"-H", "--header", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"}
# Workflows that release or deploy, by a word of their name, file, or inputs; a numeric id names no workflow here,
# and the branch or tag given to --ref is no workflow (gh_run_words).
HUMAN_WORKFLOWS = re.compile(r"(?i)deploy|release|publish|rollback|(?<![a-z])prod(?:uction)?(?![a-z])")
GH_API_PROTECTED = re.compile(r"rulesets|environments|protection|collaborators|/hooks|/keys|secrets|variables|/teams|"
                              r"/merges|/merge-upstream|git/refs|/actions/permissions|/contents/|/rename/?$|"
                              r"/transfer/?$|/(?:members|memberships|invitations)(?:/|$)")
GH_API_ROOT = re.compile(r"/*(?:repos/[^/]+(?:/[^/]+)?|(?:repositories|orgs|organizations)/[^/]+)/?")  # repos/$REPO too
GH_API_REVIEW = re.compile(r"/pulls/[^/]+/reviews(?:/[^/]+/events)?/?$")
GH_API_WORKFLOW = re.compile(r"actions/workflows/(?P<wf>[^/]+)/(?:dispatches|runs)\b")
GH_API_RUNS = re.compile(r"/pending_deployments/?$|^/*(?:repos/[^/]+|repositories)/[^/]+/(?:deployments|dispatches)/?$")
GRAPHQL_APPROVAL = re.compile(r"\b(?:addPullRequestReview|submitPullRequestReview)\b")
GRAPHQL_HUMAN = re.compile(r"\b(?:mergePullRequest|mergeBranch|createCommitOnBranch|archiveRepository|"
                           r"update(?:Repository|Organization)\w*|approveDeployments|createDeployment|updateRefs|"
                           r"(?:create|update|delete)(?:Ref|Release|BranchProtectionRule|RepositoryRuleset|"
                           r"Environment))\b")
SQUASH_ONLY = "pull requests are squash-merged only (gh pr merge --squash --auto)"
HUMAN_RELEASES = "GitHub Releases are created by the 'release-tag' workflow"
HUMAN_RUNS = "releases and production deployments are triggered by humans"
HUMAN_PROTECTION = "changing repository protection, access, refs, or secrets through the API is for humans"
HUMAN_APPROVAL = "agents never approve pull requests; the reviewer subagent posts a comment and the sdlc/review status"
BLIND_GRAPHQL = "GraphQL from a file cannot be checked; pass the query inline with -f query=..."


def gh_command_words(args: list[str]) -> list[int]:
    """The places in args, the words after gh, of the command group and its action (at most two), found as gh
    (cobra) finds command names: a word that does not start with - is a name; --name or a two-letter -x without =
    also takes the next word as its value (cobra does so for every flag it does not know as boolean; a boolean flag
    before the action, --help or --version, only prints text); other words that start with - stand alone; --
    ends the search. An empty argument (EMPTY_WORD) is a value when a flag takes it and never a name.
    gh pr -R o/r merge 3 -> [0, 3]; gh -X PUT api repos/o/r -> [2, 3]; gh pr --repo "" merge -> [0, 3]."""
    found, i = [], 0
    while i < len(args) and len(found) < 2 and args[i] != "--":
        a = args[i]
        if not a.startswith("-") and a != EMPTY_WORD:
            found.append(i)
        elif a.startswith("-") and "=" not in a and (a.startswith("--") or len(a) == 2):
            i += 1
        i += 1
    return found


def gh_api_option(arg: str) -> tuple[str, str | None]:
    """(option, the value attached to it or None) of one word after gh api that starts with - : --method=PUT, -XPUT,
    -X=PUT, -fk=v, -X; -i (--include) before another letter of a cluster is dropped (-iX PUT, -iXPUT, -if k=v)."""
    if arg.startswith("--"):
        name, bound, value = arg.partition("=")
        return name, value if bound else None
    arg = re.sub(r"^-i+(?=.)", "-", arg)
    value = arg[2:].removeprefix("=") if len(arg) > 3 else arg[2:]  # the value of a bare -t= is "="
    return arg[:2], value or None


def gh_api_request(rest: list[str]) -> tuple[str, str, list[str], set[str]]:
    """(METHOD, path, fields as "key=value", unread) of the words after gh api, in any order. path has no https://host/
    before it, and its ?query counts as fields. Without -X or --method gh sends POST for a field or --input, else GET.
    unread: what comes from a file the guard does not read: the key of -F/--field key=@file, "" for --input."""
    method, path, fields, unread, i = "", "", [], set(), 0
    while i < len(rest):
        arg, i = rest[i], i + 1
        if not arg.startswith("-"):
            path = path or ("" if arg == EMPTY_WORD else arg)
            continue
        name, value = gh_api_option(arg)
        kind = GH_API_OPTIONS.get(name, "")
        if (kind or name in GH_API_VALUE_FLAGS) and value is None and i < len(rest):
            value, i = rest[i], i + 1
        key, _, content = (value or "").partition("=")
        if kind == "method":
            method = value or ""
        elif kind == "input":
            unread.add("")
        elif kind:
            fields.append(value or "")
            unread.update([key] if kind == "field" and content.startswith("@") else [])
    method = method or ("POST" if fields or unread else "GET")
    path, _, query = path.partition("#")[0].partition("?")
    path = re.sub(r"(?i)^https?://[^/]+/(?:api/(?:v3/)?)?", "", path)  # api/: Enterprise Server
    return method.upper(), path, fields + query.split("&"), unread


def gh_run_words(rest: list[str]) -> list[str]:
    """The words after gh workflow run that name the workflow or carry an input: every word but the branch or tag
    given to --ref or -r (a ref named release/1.4 or fix/TASK-9-deploy-log is no deployment)."""
    return [a for i, a in enumerate(rest)
            if not a.startswith("--ref=") and not (i and rest[i - 1] in ("--ref", "-r"))]


def check_gh_api(rest: list[str]) -> str | None:
    """gh api with a method that writes, by its path, in this order: protection, access, refs, secrets, file contents, a
    transfer, members, or the repository or organization itself; a merge of a pull request; a release; an approving
    review (event=APPROVE, or an event the guard cannot read); a run of a release or deployment workflow, a deployment,
    its approval, or an event that starts workflows without naming them (repos/o/r/dispatches); GraphQL from
    a file, an approving review, or a mutation that merges, commits, deploys, or changes the settings."""
    method, path, fields, unread = gh_api_request(rest)
    text = " ".join(fields)
    if method in ("GET", "HEAD"):
        return None
    if GH_API_PROTECTED.search(path) or GH_API_ROOT.fullmatch(path):
        return HUMAN_PROTECTION
    if re.search(r"/pulls/[^/]+/merge/?$", path):
        return SQUASH_ONLY
    if re.search(r"/releases(?:/|$)", path):
        return HUMAN_RELEASES
    if GH_API_REVIEW.search(path) and (unread & {"", "event"} or "event=approve" in map(str.lower, fields)):
        return HUMAN_APPROVAL
    workflow = GH_API_WORKFLOW.search(path)
    if GH_API_RUNS.search(path) or workflow and (
            workflow["wf"].isdigit() or HUMAN_WORKFLOWS.search(workflow["wf"])):
        return HUMAN_RUNS
    if path.strip("/") != "graphql":
        return None
    if unread:
        return BLIND_GRAPHQL
    if GRAPHQL_APPROVAL.search(text) and re.search(r"\bAPPROVE\b", text):
        return HUMAN_APPROVAL
    return HUMAN_PROTECTION if GRAPHQL_HUMAN.search(text) else None


def check_gh(args: list[str]) -> str | None:
    """The rules for gh; args are the words after gh. The group and the action are found behind flags
    (gh_command_words: gh pr -R o/r merge, gh -R o/r pr review), aliases count (GH_GROUP_ALIASES,
    GH_ACTION_ALIASES), and rest is every other word."""
    words = gh_command_words(args)
    if not words:
        return None
    group = GH_GROUP_ALIASES.get(args[words[0]], args[words[0]])
    action = args[words[1]] if len(words) > 1 else ""
    action = GH_ACTION_ALIASES.get((group, action), action)
    rest = [a for i, a in enumerate(args) if i not in words[:1 if group == "api" else 2]]
    if group == "auth" and gh_auth_prints_token([a for i, a in enumerate(args) if i != words[0]]):
        return TOKEN_REASON
    if group == "repo" and action in ("delete", "archive", "rename", "edit"):
        return "repository settings and deletion are one-way doors for humans"
    if group == "pr" and action == "merge":
        if "--admin" in rest:
            return "bypassing branch protection is not allowed"
        if {"--merge", "-m", "--rebase", "-r"} & set(rest):
            return SQUASH_ONLY
    if group == "pr" and action == "review" and {"--approve", "-a"} & set(rest):
        return HUMAN_APPROVAL
    if group == "release" and action in ("create", "delete", "edit"):
        return HUMAN_RELEASES
    if group in ("secret", "variable", "ruleset") and action in ("set", "delete", "create", "edit"):
        return "secrets, variables, and rulesets are managed by humans"
    if group == "workflow" and action == "run":
        if any(a.isdigit() or HUMAN_WORKFLOWS.search(a) for a in gh_run_words(rest)):
            return HUMAN_RUNS
    return check_gh_api(rest) if group == "api" else None


def check_rm(args: list[str], powershell: bool) -> str | None:
    flags = "".join(a.lstrip("-").lower() for a in args if a.startswith("-"))
    recursive = ("r" in flags or "recurse" in flags) if not powershell else "recurse" in flags
    if not recursive and not powershell:
        return None
    for target in (a for a in args if not a.startswith("-")):
        if DANGEROUS_TARGETS.match(target.rstrip("\\")) or target.rstrip("/\\").endswith(".git"):
            return f"recursive delete of '{target}' (workspace, home, root, or .git) is not allowed"
    return None


PYTHON_VALUE_OPTIONS = {"-X", "-W", "-Q", "--check-hash-based-pycs"}
POWERSHELLS = {"pwsh", "powershell", "pwsh.exe", "powershell.exe"}
SHELLS |= {"bash.exe", "sh.exe", "zsh.exe", "dash.exe"}  # how Windows names them; every rule reads their code too
WRAPPERS |= {"source", "winpty"}  # bash's long name of the dot, and the console helper of Git for Windows
PYTHON_JOINED = re.compile(r"-[bBdEhiIOPqRsSuvVx?]*([cm])(.*)", re.S)  # -c and -m, also as -Pc, -mmodule, -c"code"


def python_target(args: list[str]) -> tuple[str, str, list[str]]:
    """(kind, value, rest) of a python command line: ("c", code), ("m", module), ("script", name), or ("stdin", "")."""
    i = 0
    while i < len(args):
        a = args[i]
        joined = PYTHON_JOINED.fullmatch(a)
        words = ([joined[2]] if joined[2] else []) + args[i + 1:] if joined else []
        if words:
            return ("c", " ".join(words), []) if joined[1] == "c" else ("m", words[0].lower(), words[1:])
        if a in PYTHON_VALUE_OPTIONS:
            i += 2
            continue
        if a == "-" or not a.startswith("-"):
            return ("stdin", "", args[i + 1:]) if a == "-" else ("script", name_of(a), args[i + 1:])
        i += 1
    return "stdin", "", []


def check_script(exe: str, args: list[str]) -> str | None:
    """python <script> / python -m <module> / python -c <code>, or a .py script run directly."""
    name, rest = "", []
    if exe.endswith(".py"):
        name, rest = exe, args
    elif PYTHON.match(exe):
        kind, value, rest = python_target(args)
        if kind == "c":
            return check_code(value) or python_writes(value)
        name = value + ".py" if kind == "m" else value
    positional = next((a for a in rest if not a.startswith("-")), "")
    if name == "questions.py" and positional in ("answer", "submit", "discard"):
        return HUMAN_ANSWERS
    if name == "autopilot.py" and positional == "run" and "--dry-run" not in rest:
        return HUMAN_AUTOPILOT
    return factory_decision([name, *rest] if name else [exe, *args], name.removesuffix(".py") in PROMPT_RUNNERS)


def tool_name(word: str) -> str:
    """The name of a factory tool in word: a path to it in any folder and any spelling Windows opens (config_form), or
    its module: sdlc/tools/state.py and sdlc.tools.state are state."""
    return name_of(config_form(word)).removesuffix(".py").split(".")[-1]


def factory_decision(words: list[str], modules: bool) -> str | None:
    """HUMAN_DECISIONS when words, one command, name a tool of DECISION_WORDS and hold a word of each of its sets behind
    that name. The tool is named by its file, or by its module behind -m, as the first word (uv run -m
    state comes here without uv run -m), or, with modules, anywhere (python -m runpy state). Whole words count, so a
    note of several words may say approved; a note of that one word is refused too."""
    names = [tool_name(word) if modules or before in ("", "-m") or ".py" in word.lower() else ""
             for before, word in zip(["", *words], words)] if {"gate", "set"}.intersection(words) else []
    for tool, sets in DECISION_WORDS.items():
        if tool in names and all(part.intersection(words[names.index(tool) + 1:]) for part in sets):
            return HUMAN_DECISIONS
    return None


def shell_command(exe: str, args: list[str]) -> tuple[str, str | None]:
    """("code", text) for bash -lc / pwsh -Command / cmd /c, ("encoded", None), ("stdin", None), or ("", None)."""
    for i, a in enumerate(args):
        low = a.lower()
        if exe in POWERSHELLS:
            flag = low[1:] if low.startswith("-") else ""
            if flag and ("encodedcommand".startswith(flag) and flag.startswith("e") or flag == "ec"):
                return "encoded", None
            if flag and ("command".startswith(flag) or flag in ("cwa", "commandwithargs")):
                rest = args[i + 1:]
                return ("stdin", None) if rest[:1] == ["-"] or not rest else ("code", " ".join(rest))
        elif exe in ("cmd", "cmd.exe"):
            if low in ("/c", "/k"):
                return "code", " ".join(args[i + 1:])
        elif re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", a):
            return "code", " ".join(args[i + 1:])
    positional = [a for a in args if not a.startswith("-")]
    return ("stdin", None) if not positional or positional[0] == "-" else ("", None)


def reads_stdin(seg: list[str]) -> bool:
    exe = name_of(seg[0])
    if PYTHON.match(exe):
        return python_target(seg[1:])[0] == "stdin"
    return exe in SHELLS and shell_command(exe, seg[1:])[0] == "stdin"


def check_config(exe: str, args: list[str], cwd: str | None = None) -> str | None:
    """Removing, emptying, or downloading over harness configuration or a folder that holds it (CLOBBER_VERBS), and
    copilot config KEY VALUE, KEY -- VALUE, or --rm, which write ~/.copilot/settings.json (with --repo or --local
    .github/copilot/settings*.json), also as gh copilot or npx @github/copilot@latest; copilot config KEY reads.
    A command that writes over the files it names (OVERWRITE_VERBS: CLOBBER_VERBS without the removers) is also
    refused for a tool-only file (tool_only)."""
    if exe in CLOBBER_VERBS:
        paths = [w for w in write_operands(args)[0] if "://" not in w or exe not in DOWNLOAD_VERBS]
        if exe == "dd":  # dd reads if=path and writes of=path
            paths = [w[3:] for w in paths if w.startswith("of=")]
        if any(guard_config(p, cwd=cwd, folders=True) for p in paths):
            return HUMAN_CONFIG
        reason = next(filter(None, (tool_only(p, cwd) for p in paths if exe in OVERWRITE_VERBS)), None)
        if reason:
            return reason
    if exe in ("gh", "gh.exe") and args[:1] == ["copilot"]:
        exe, args = "copilot", args[1:]
    if exe.split("@")[0] in COPILOT and "config" in args:
        rest = args[args.index("config") + 1:]
        values = [a for a in rest if not a.startswith("-")]
        if len(values) > 1 or any(a == "--" or a.split("=")[0] == "--rm" for a in rest):
            return HUMAN_CONFIG
    return None


# The GitHub token stays inside gh and git: nothing prints it (gh auth token, gh auth status --show-token, a git
# credential helper asked for it), and nothing writes to the GitHub API past gh, whose commands the guard reads.
TOKEN_REASON = "the GitHub token stays inside gh; agents never print it or pass it on"
GITHUB_API_HOST = re.compile(r"(?i)\b(?:api|uploads)\.github\.com\b")
PS_METHOD = re.compile(r"(?i)^-(?:me(?:t(?:h(?:o(?:d)?)?)?)?"
                       r"|cu(?:s(?:t(?:o(?:m(?:m(?:e(?:t(?:h(?:o(?:d)?)?)?)?)?)?)?)?)?)?)"
                       r"(?::(?P<value>.+))?$")  # -Method and PowerShell 7's -CustomMethod, also shortened
PS_BODY = re.compile(r"(?i)^-(?:body|infile|form)(?::.*)?$")
CURL_SHORT_VALUE = set("AbcCdDeEFHKmoQrTuUwxXyYz")  # the short options of curl that take a value
CURL_BODY = {"-d", "-F", "-T"}
LONG_BODY = {"--json", "--form", "--upload-file", "--form-string", "--post-data", "--post-file",
             "--body-data", "--body-file"}  # curl and wget; every --data* option counts too
HTTP_REASON = ("raw HTTP writes to the GitHub API bypass the guard; use the gh commands it checks "
               "(gh pr create, gh api .../statuses)")


def program_base(exe: str) -> str:
    """exe, a name_of() result, without a Windows program suffix: curl.exe -> curl, npm.cmd -> npm."""
    return re.sub(r"\.(?:exe|cmd|bat|ps1)$", "", exe)


def show_token(arg: str) -> bool:
    """arg makes gh auth status print the token: --show-token, --show-token=<not false or 0>, or a word with one
    dash whose letters hold t (-t, -at, -t=1; -a alone does not)."""
    if arg.startswith("--show-token"):
        return arg == "--show-token" or arg[:13] == "--show-token=" and arg[13:].lower() not in ("false", "0")
    return arg.startswith("-") and not arg.startswith("--") and "t" in arg[1:].lower()


def gh_auth_prints_token(words: list[str]) -> bool:
    """words, every word of a gh auth command but auth itself, can print the token: a word that is no flag is
    token or git-credential, or is status while a show_token() word stands anywhere. Read without finding the
    action: gh takes a flag before the action with the next word as its value (gh auth -h github.com token)."""
    plain = {w for w in words if not w.startswith("-")}
    return bool({"token", "git-credential"} & plain) or "status" in plain and any(map(show_token, words))


def curl_short(args: list[str]) -> list[tuple[str, str]]:
    """(short option, its value) for the words of curl with one dash, clusters included: -sXPOST, -sX POST,
    -sd @r.json, -fsSLo out; an option without a value gets ""."""
    out, i = [], 0
    while i < len(args):
        arg, i = args[i], i + 1
        letters = arg[1:] if arg.startswith("-") and not arg.startswith("--") else ""
        for n, letter in enumerate(letters):
            if letter not in CURL_SHORT_VALUE:
                out.append((f"-{letter}", ""))
                continue
            value = letters[n + 1:]
            if not value and i < len(args):
                value, i = args[i], i + 1
            out.append((f"-{letter}", value))
            break
    return out


def check_http(exe: str, args: list[str]) -> str | None:
    """curl, wget, Invoke-RestMethod, or Invoke-WebRequest (exe: its name without a suffix) that writes to
    api.github.com or uploads.github.com: a method other than GET, HEAD, or OPTIONS, or a request body."""
    if not any(GITHUB_API_HOST.search(a) for a in args):
        return None
    method, body = "", False
    for i, arg in enumerate(args):
        ps = PS_METHOD.match(arg)
        if arg in ("--request", "--method") or ps and not ps["value"]:
            method = args[i + 1] if i + 1 < len(args) else method
        elif arg.startswith(("--request=", "--method=")) or ps:
            method = ps["value"] if ps else arg.partition("=")[2]
        body = body or arg.split("=")[0] in LONG_BODY or arg.startswith("--data") or bool(PS_BODY.match(arg))
    for flag, value in curl_short(args) if exe == "curl" else []:
        method = value if flag == "-X" and value else method
        body = body or flag in CURL_BODY
    return HTTP_REASON if body or method.upper() not in ("", "GET", "HEAD", "OPTIONS") else None


# Subcommands for people of programs that take options before the subcommand, where the whole-command patterns
# (PATTERNS) miss them: npm --prefix sub publish, terraform -chdir=prod apply, kubectl -n app drain node1.
# Per program: the subcommands, its options that take no value, the reason (the constants above PATTERNS).
NODE_PLAIN = {"-s", "--silent", "-q", "--quiet", "-d", "--verbose", "-g", "--global", "--json", "-y", "--yes",
              "--offline", "-r", "--recursive"}
CARGO_PLAIN = {"-q", "--quiet", "-v", "--verbose", "--offline", "--locked", "--frozen"}
HUMAN_VERBS = {
    "terraform": ({"apply", "destroy"}, set(), INFRASTRUCTURE), "tofu": ({"apply", "destroy"}, set(), INFRASTRUCTURE),
    "pulumi": ({"up", "destroy"}, set(), INFRASTRUCTURE), "kubectl": ({"delete", "drain"}, set(), CLUSTER),
    "npm": ({"publish"}, NODE_PLAIN, PUBLISHING), "pnpm": ({"publish"}, NODE_PLAIN, PUBLISHING),
    "yarn": ({"publish"}, NODE_PLAIN, PUBLISHING), "cargo": ({"publish"}, CARGO_PLAIN, PUBLISHING),
}


def subcommands(args: list[str], plain: set[str]) -> list[str]:
    """The words of args, the arguments of a program, that may be its subcommand: the first word that is no option,
    and before it the word after every option that may take it as its value (an option without = that is not in
    plain: a word after --prefix is its value, a word after an option this table does not know may be either, so
    both readings count, fail closed). A word that starts with + is an option without a value (cargo +nightly).
    npm --prefix sub publish -> sub, publish; npm --silent run publish -> run."""
    found, i = [], 0
    while i < len(args):
        arg, i = args[i], i + 1
        if not arg.startswith(("-", "+")):
            return found + [arg]
        if arg.startswith("-") and "=" not in arg and arg not in plain and i < len(args) and args[i][:1] != "-":
            found.append(args[i])
            i += 1
    return found


def check_verbs(exe: str, args: list[str]) -> str | None:
    """A subcommand for people (HUMAN_VERBS) of exe, a program name without its suffix, among the words that may
    be its subcommand (subcommands). yarn npm <subcommand> runs npm's, so for yarn the word npm is left out."""
    verbs, plain, reason = HUMAN_VERBS.get(exe, (set(), set(), None))
    words = [a for a in args if a != "npm"] if exe == "yarn" else args
    return reason if any(word in verbs for word in subcommands(words, plain)) else None


def check_segment(raw: list[str], cwd: str | None, depth: int = 0) -> str | None:
    """The rules for the raw words of one command. The same command comes back in several readings of its line,
    so the answer is kept per command (check_raw)."""
    return check_raw(tuple(raw), cwd, depth)


def recorder(word: str) -> bool:
    """word is human_input.py or its module (tool_name)."""
    return tool_name(word) == "human_input"


def prompt_code(code: str) -> bool:
    """Python code that starts the recorder: PROMPT_CALL behind the first PROMPT_IMPORT, or PROMPT_RUN."""
    first = PROMPT_IMPORT.search(code)
    return bool(first and PROMPT_CALL.search(code, first.end()) or PROMPT_RUN.search(code))


@functools.lru_cache(maxsize=None)
def prompt_hook(raw: tuple[str, ...], fed: bool) -> str | None:
    """HUMAN_PROMPT when one command starts the recorder of a person's decisions: human_input.py as a script, as a
    module, behind a module that runs it, or by code of python -c, or a launcher with the word prompt. The harness
    starts its hooks itself, not with a tool, so its own call never comes here. The file run directly counts only with a
    redirect or when it is fed (check_segments): alone at the start of a line it reads nothing and records nothing, and
    there it is mostly the next file of a list, on a continued line or in an array."""
    try:
        runs = commands(list(raw))
    except OverflowError:  # as in check_raw
        return HUMAN_WRAPPERS
    for seg in runs:
        exe = name_of(seg[0])
        if PYTHON.match(exe):
            kind, value, rest = python_target(seg[1:])
            found = prompt_code(value) if kind == "c" else recorder(value) or (
                kind == "m" and value in PROMPT_RUNNERS and any(map(recorder, rest)))
        else:
            names = [name_of(config_form(word)) for word in (seg if exe in SHELLS else seg[:1])]
            at = next((i for i, name in enumerate(names) if name in PROMPT_LAUNCHERS), len(seg))
            found = any(word.lower().split(":")[-1] == "prompt" for word in seg[at + 1:])  # also -Kind:prompt
            found = found or names[0] == "human_input.py" and (fed or any("<" in word for word in raw))
        if found:
            return HUMAN_PROMPT
    return None


def fed_prompt_hook(command: str) -> str | None:
    """HUMAN_PROMPT when a line starts the recorder in a way no single command shows: PROMPT_JOINED, or a heredoc, a
    pipe, or a here-string that feeds such code to python. A heredoc is only judged here when python reads its code
    from stdin."""
    if not PROMPT_NAME.search(command):
        return None
    line, bodies = split_heredocs(command)
    segs = raw_segments(line)
    try:
        fed = any(PYTHON.match(name_of(seg[0])) and reads_stdin(seg) for _, raw in segs for seg in commands(raw))
    except OverflowError:  # check_raw refuses this command
        return None
    texts = [body for _, body in bodies] + [
        unquote(word).lstrip("<") for (_, raw), (sep, _) in zip(segs, segs[1:] + [("", [])])
        if sep == "|" or any(word.startswith("<<<") for word in raw) for word in raw]
    return HUMAN_PROMPT if PROMPT_JOINED.search(line) or fed and any(map(prompt_code, texts)) else None


@functools.lru_cache(maxsize=None)
def check_raw(raw: tuple[str, ...], cwd: str | None, depth: int) -> str | None:
    """check_segment for raw as a tuple: the targets of its redirects, a GIT_CONFIG* variable it sets, itself or
    behind a lead word of PowerShell (sets_git_config, behind), then every command it may run (commands)."""
    targets = redirect_targets(list(raw))
    if any(ANSWER_PATH.search(t) for t in targets):
        return HUMAN_FILES
    if any(planted(t) for t in targets if t):
        return HUMAN_PROGRAMS
    if any(guard_config(t, cwd=cwd) for t in targets if t):
        return HUMAN_CONFIG
    reason = next(filter(None, (tool_only(t, cwd) for t in targets)), None)
    if reason:
        return reason
    if sets_git_config([w for w in map(unquote, raw) if w]):
        return PUSH_REASON
    try:
        runs = commands(list(raw))
        tails = behind(plain_words(list(raw)))
    except OverflowError:  # too many readings behind a wrapper's options or lead words: refused unchecked (fail closed)
        return HUMAN_WRAPPERS
    if any(map(sets_git_config, tails)):  # $null = Set-Item env:GIT_CONFIG_GLOBAL x
        return PUSH_REASON
    # The first reading of a command with a redirect keeps it as words (2>&1, >log); bash does not pass them to git,
    # so git's rules read only the readings without redirects, which commands() always holds too (TASK-364).
    kept = strip_wrappers([w for w in map(unquote, raw) if w]) if plain_words(list(raw)) != list(raw) else None
    reason = next((reason for reason in (check_run(seg, cwd, depth, git=seg != kept) for seg in runs) if reason), None)
    if reason or all(map(unquote, raw)):
        return reason
    # gh takes an empty argument as the value of the flag before it (gh pr --repo "" merge 3 --admin merges), so a
    # command with one is read once more for gh with its empty arguments kept (EMPTY_WORD).
    kept_empty = [seg for seg in commands(list(raw), EMPTY_WORD) if name_of(seg[0]) in ("gh", "gh.exe")]
    return next((reason for reason in map(check_gh, (seg[1:] for seg in kept_empty)) if reason), None)


def check_run(seg: list[str], cwd: str | None, depth: int, git: bool = True) -> str | None:
    """The rules for one command: seg is its name and its arguments (one of commands()); git: also git's rules."""
    exe = name_of(seg[0])
    args = seg[1:]
    reason = (check_writes(exe, args, cwd) or check_script(exe, args) or check_config(exe, args, cwd)
              or check_edits(program_base(exe), args, cwd) or check_verbs(program_base(exe), args))
    if reason:
        return reason
    if exe in CLAUDE and (SKIP_PERMISSIONS & set(args) or "--permission-mode=bypassPermissions" in args
                          or any(a == "--permission-mode" and b == "bypassPermissions" for a, b in zip(args, args[1:]))):
        return "running Claude Code without permission checks is not allowed"
    if exe in SHELLS:
        kind, code = shell_command(exe, args)
        if kind == "encoded":
            return "encoded PowerShell commands cannot be checked"
        if kind == "code" and depth < 3:
            return check_code(code or "") or check_command(code or "", cwd, depth + 1)
        return None
    if exe in ("eval", "invoke-expression", "iex") and depth < 3:
        return check_command(" ".join(args), cwd, depth + 1)
    if exe in ("git", "git.exe"):
        return check_git(args, cwd) if git else None
    if exe in ("gh", "gh.exe"):
        return check_gh(args)
    if program_base(exe).startswith("git-credential-") and "get" in args:
        return TOKEN_REASON
    if program_base(exe) in DOWNLOAD_VERBS:
        return check_http(program_base(exe), args)
    if exe in ("rm", "rmdir"):
        return check_rm(args, powershell=False)
    if exe in ("remove-item", "ri", "del", "erase", "rd"):
        return check_rm(args, powershell=True)
    return None


def check_patterns(text: str) -> str | None:
    """The reason of the first whole-command pattern (PATTERNS) that text matches."""
    return next((reason for pattern, reason in PATTERNS if re.search(pattern, text)), None)


@functools.lru_cache(maxsize=None)
def shell_line(opener: str) -> bool:
    """A shell is among the commands of opener, the line that opens a heredoc, in one of the readings of that line:
    as written, as bash reads its quotes (bash_quotes), or with its brace lists written out ({bash,} <<EOF). Lists
    too large to write out count as a shell; check_words refuses that line. Kept per line: a line may open many
    heredocs."""
    try:
        for text in readings(opener):
            plain = lex(text)
            for words in [plain] + brace_readings(plain):
                segs = word_segments(words) + nested(words, True) + nested(words, False)
                if any(name_of(seg[0]) in SHELLS for _, raw in segs for seg in commands(raw)):
                    return True
    except OverflowError:
        return True
    return False


def check_command(command: str, cwd: str | None = None, depth: int = 0) -> str | None:
    reason = check_patterns(command) or fed_prompt_hook(command)
    if reason:
        return reason
    command, bodies = split_heredocs(command)
    for opener, body in bodies:  # text fed to an interpreter is code; any other heredoc is data (a message)
        reason = check_code(body) or (python_writes(body) if PYTHON_WORD.search(opener) else None)
        if not reason and depth < 3 and shell_line(opener):
            reason = check_command(body, cwd, depth + 1)
        if reason:
            return reason
    for text in readings(command):
        reason = check_patterns(" ".join(tokens(text))) or check_text(text, cwd, depth)
        if reason:
            return reason
    return None


def check_text(command: str, cwd: str | None, depth: int) -> str | None:
    """One reading of a command line without its heredoc bodies: what its $(...) and backticks run, then its words."""
    if depth < 3:
        for inner in dict.fromkeys(substitutions(command)):  # each body once
            reason = check_command(inner, cwd, depth + 1)
            if reason:
                return reason
    return check_words(lex(command), cwd, depth)


def check_words(plain: list[str], cwd: str | None, depth: int) -> str | None:
    """The words of a command line (lex) as written, as before, and with every brace list written out
    (brace_readings): bash makes several words of a list, so rm {x,.claude/settings.json} removes both files and
    {rm,-rf,.claude} is a command. The patterns read the written-out text too."""
    reason = check_reading(plain, cwd, depth)
    if reason:
        return reason
    try:
        wides = brace_readings(plain)
    except OverflowError:  # too many words, or too long a word, to write out: refused unchecked (fail closed)
        return HUMAN_BRACES
    for wide in wides:
        reason = check_patterns(" ".join(wide)) or check_reading(wide, cwd, depth)
        if reason:
            return reason
    return None


def check_reading(words: list[str], cwd: str | None, depth: int) -> str | None:
    """The commands of one list of words in each way of cutting it that differs: as before (word_segments), with
    every group as a command list of its own (nested), and the same with { and } as text, which is how bash reads
    them inside a command (git push { --force origin main })."""
    done: list[list[tuple[str, list[str]]]] = []
    for segs in (word_segments(words), nested(words, True), nested(words, False)):
        if segs not in done:
            done.append(segs)
            reason = check_segments(segs, cwd, depth)
            if reason:
                return reason
    return None


def check_segments(segs: list[tuple[str, list[str]]], cwd: str | None, depth: int) -> str | None:
    """The commands of one reading (check_words): each on its own (check_segment), and the text a pipe feeds into an
    interpreter as code. grouped: a < stands behind a group, { x; } 2>&1 < y. fed (prompt_hook): the command may get
    its stdin from a pipe, a group, or, as the first command of a code string or $(...), from what runs that."""
    grouped = any("<" in " ".join(raw) and next(word for word in raw if word not in STARTERS)[0] in "(<"
                  for _, raw in segs)
    for n, (sep, raw) in enumerate(segs):
        fed = grouped or sep != "\n" and (sep != "" or depth > 0)
        name = raw[0].strip("(){}") or raw[0]  # (x) is one word in the reading of nested()
        reason = check_segment(raw, cwd, depth) or prompt_hook((name, *raw[1:]), fed)
        if reason:
            return reason
        if sep == "|" and n and depth < 3 and any(reads_stdin(seg) for seg in commands(raw)):
            for prev in commands(segs[n - 1][1]):  # text piped into an interpreter is code
                text = " ".join(prev[1:])
                reason = check_code(text) or python_writes(text) or check_command(text, cwd, depth + 1)
                if reason:
                    return reason
    return None


def relative(path: str, root: Path) -> str:
    """Path relative to the checkout that contains it (the project or a subagent's worktree)."""
    p = Path(path)
    if not p.is_absolute():
        p = root / p
    p = p.resolve()
    for parent in [p, *p.parents]:
        if (parent / ".git").exists():
            return p.relative_to(parent).as_posix()
    try:
        return p.relative_to(root.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def checkout_of(path: str, root: Path) -> Path | None:
    """The checkout (project or worktree) that contains path, or None outside any repository."""
    p = Path(path)
    if not p.is_absolute():
        p = root / p
    for parent in p.resolve().parents:
        if (parent / ".git").exists():
            return parent
    return None


def branch_of(checkout: Path) -> str:
    """Current branch (also before the first commit), "HEAD" when detached, "" when git cannot tell."""
    try:
        r = subprocess.run(["git", "symbolic-ref", "--short", "-q", "HEAD"], cwd=checkout, capture_output=True,
                           text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else "HEAD" if r.returncode == 1 else ""


def spec_names_branch(tasks: Path, branch: str) -> bool:
    line = re.compile(rf"^branch:\s*['\"]?{re.escape(branch)}['\"]?\s*(?:#.*)?$", re.M)
    for spec in tasks.glob("*.yaml"):
        if spec.name.startswith("_"):
            continue
        try:
            if line.search(spec.read_text(encoding="utf-8", errors="replace")):
                return True
        except OSError:
            continue
    return False


def check_spec(path: str, root: Path) -> str | None:
    """Block code edits on a branch without a task spec (documents and factory files are free)."""
    if os.environ.get("SDLC_SPEC_GATE", "").lower() in ("off", "0", "false"):
        return None  # set by a person when starting the harness; the guard blocks agents from setting it
    checkout = checkout_of(path, root)
    if checkout is None or not (checkout / "tasks" / "_template.yaml").is_file():
        return None
    p = Path(path) if Path(path).is_absolute() else root / path
    try:
        rel = p.resolve().relative_to(checkout).as_posix()
    except ValueError:
        return None
    if rel.startswith(SPEC_FREE) or rel.lower().endswith(".md") or "/" not in rel and rel.startswith("."):
        return None
    tasks = checkout / "tasks"
    if os.environ.get("SDLC_RUNNER_TASK"):
        return None  # runner.py starts sessions only for valid, ready specs
    branch = branch_of(checkout)
    if not branch:
        return None  # git unavailable: the PR rules still apply
    if branch == "HEAD":
        detail = "detached HEAD: switch to the spec's branch first"
    elif PROTECTED_BRANCH.match(branch):
        detail = f"{branch} is never edited directly; work on the spec's branch"
    elif any((tasks / f"{t}.yaml").is_file() for t in TICKET_IN_BRANCH.findall(branch)) \
            or spec_names_branch(tasks, branch):
        return None
    else:
        detail = f"no tasks/<ID>.yaml for branch {branch}"
    return SPEC_GATE.format(detail=detail)


def check_file(path: str, root: Path, only_write: list[str] | None = None) -> str | None:
    rel = relative(path, root)
    if only_write is not None and not any(rel == w or rel.startswith(w.rstrip("/") + "/") for w in only_write):
        return f"this role may write only: {', '.join(only_write)}"
    reason = tool_only_rule(rel)
    if reason:
        return reason
    if guard_config(rel, anywhere=Path(rel).is_absolute() or rel.startswith(("~", "$", "%"))):
        return f"{rel} is not edited directly: {HUMAN_CONFIG}"
    if DECISION_FILE.match(rel):
        return f"{rel} records a person's decision (dashboard, chat, questions.py submit); agents do not write it"
    if SECRET_FILE.search(rel):
        return "never write .env files (only .env.example)"
    if planted(rel):
        return HUMAN_PROGRAMS
    return check_spec(path, root)


def check(command: str) -> str | None:
    """Backward-compatible entry point for a shell command."""
    return check_command(command)


# Tool names per platform: Claude Code (and Copilot's Claude-compatible payloads), Factory Droid,
# and Copilot's native names.
SHELL_TOOLS = {"Bash", "PowerShell", "Execute", "bash", "powershell", "shell"}
FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "Create", "ApplyPatch", "edit", "create",
              "str_replace_editor", "apply_patch"}
PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File:\s*(.+?)\s*$|^\*\*\* Move to:\s*(.+?)\s*$", re.M)


def file_paths(tool_input: dict) -> list[str]:
    """Paths a file tool will write: path fields of all platforms plus the files named in a patch."""
    paths = [str(tool_input[k]) for k in ("file_path", "path", "notebook_path", "filePath") if tool_input.get(k)]
    for value in tool_input.values():
        if isinstance(value, str) and "*** " in value:
            paths += [a or b for a, b in PATCH_FILE.findall(value)]
    return paths


# Text that only names a command (message_free): messages of git and gh in single quotes, and a quoted heredoc for -F -.
GIT_MESSAGE_COMMANDS = {"commit", "tag", "notes", "merge"}
QUIET_GIT_COMMANDS = {"add", "status", "push", "switch", "checkout", "fetch", "pull", "restore", "stash"}
QUIET_OPTIONS = {"-A", "--all", "-u", "--set-upstream", "-b", "-B", "-c", "-f", "--force-with-lease", "--tags",
                 "--prune", "--rebase", "--ff-only", "--staged", "--short", "--porcelain", "--track", "--dry-run",
                 "-q", "--quiet", "-v", "--"}  # all the options a quiet git command may take: none names a program
MESSAGE_FLAGS = {"-m", "-am", "--message", "-b", "--body", "-t", "--title"}
# All the options a message command may take, a value as a word of its own. Each is spelled in full, so a rule that
# compares whole words reads it: no -e or --edit (an editor), no cluster (-qn), no short form (--no-veri), no -n.x.
MESSAGE_OPTIONS = MESSAGE_FLAGS | {
    "-", "--", "-C", "-a", "--all", "--amend", "--allow-empty", "--no-edit", "-s", "--signoff", "-q", "--quiet", "-F",
    "--file", "--body-file", "--annotate", "--no-ff", "--ff-only", "--squash", "--draft", "--fill", "--base", "--head",
    "--repo", "--label", "--add-label"}
POWERSHELL_TOOLS = {"PowerShell", "powershell"}
# All that a command line may hold for text to be taken out of it, for bash (False) and for PowerShell (True):
# blanks, the ends of a command (; && || and a line break), plain words, words in single quotes on one line, in bash
# <<'TAG' at the end of a line (plain_commands reads its body), in PowerShell a here-string @'...'@. No shell expands
# any of these: there is no $, double quote, backtick, parenthesis, brace, wildcard, ~, !, #, pipe, or redirect, and
# in bash no backslash. A word is plain or quoted, never both, and a blank or an end follows it. PowerShell hands a
# string with a double quote in it or a backslash at its end to a program as several arguments (Windows PowerShell
# 5.1; pwsh 7 after $PSNativeCommandArgumentPassing = 'Legacy'), so such a string is not plain there.
PLAIN = {
    False: re.compile(r"""(?P<blank> +)|(?P<end>&&|\|\||[;\n])|(?P<doc><<'(?P<tag>[A-Za-z_][A-Za-z0-9_]*)'\n)"""
                      r"""|(?P<word>(?:[\w@.:/+-][\w@.:/+=-]*|(?:'[^'\n]*')+)(?=[ \n;&|]))""", re.A),
    True: re.compile(r"""(?P<blank> +)|(?P<end>&&|\|\||[;\n])"""
                     r"""|(?P<word>(?:[\w.:/\\+-][\w.:/\\+=-]*|(?:'[^'"\n]*(?<!\\)')+"""
                     r"""|@'\n(?:(?!'@)[^"\n]*\n)*(?<!\\\n)'@)(?=[ \n;&|]))""", re.A),
}
# All but printable ASCII and a line break. A typographic quote ends a PowerShell string, a carriage return can end a
# heredoc in Git Bash, and a shell that reads its commands as keystrokes (bash -i) completes at a tab and takes
# other bytes for editing keys.
UNPLAIN = re.compile(r"[^\n -~]")
QUIET_WORD = re.compile(r"(?!-)[^:']*(?::[^:']+)?")  # no option, no quote; one colon at most (a refspec, a drive)
HINTED = re.compile(r"""(?:^|\s)(?:-a?m|--message|-b|--body|-t|--title)[ =]@?\"""")  # a message in double quotes
QUOTE_HINT = ("(text in double quotes is checked like a command, because the shell expands it: text that only names "
              "a command goes in single quotes (-m '...'), in git commit -F - <<'EOF', in PowerShell in @'...'@, or "
              "in a file for -F or --body-file)")


def git_words(words: list[str]) -> list[str]:
    """The words after git and its -C <folder> options, a folder being a plain word that is no option; none for
    another command (also git -c, VAR=value git)."""
    first = 1
    while words[first:first + 1] == ["-C"] and QUIET_WORD.fullmatch("".join(words[first + 1:first + 2])):
        first += 2
    return words[first:] if words[0].lower() in ("git", "git.exe") else []


def message_command(words: list[str]) -> bool:
    """git commit/tag/notes/merge or gh pr/issue as it is (no VAR=value, wrapper, or path before it, no git -c)
    with no option beyond MESSAGE_OPTIONS: it sends its message to git or GitHub and never runs it. PowerShell hands
    the word -n.x on as -n and .x and cannot parse -n: at the end of a command; neither is in the set. gh reads -am
    as -a and -m (gh pr review -a approves), so for gh it is no option of the set."""
    rest = git_words(words)
    if any(w.startswith("-") and w not in MESSAGE_OPTIONS for w in words):
        return False
    if rest:
        return rest[0] in GIT_MESSAGE_COMMANDS
    return words[0].lower() in ("gh", "gh.exe") and words[1:2] in (["pr"], ["issue"]) and "-am" not in words


def quiet_command(words: list[str]) -> bool:
    """cd <folder>, or git add, status, push, switch, checkout, fetch, pull, restore, or stash, in plain words with
    no option beyond QUIET_OPTIONS and no word with two colons (a remote helper). So none of them runs an argument
    or hands a message on: git fetch --upload-pack=sh .git/COMMIT_EDITMSG, also spelled --upl=, would run the
    message that git commit has just written there, and git log, show, rebase -x, bisect run, config, an alias, or
    another program on the same line could (git commit -m '...' && git rebase -x 'git log -1 --format=%B | sh')."""
    rest = git_words(words)
    if words[0] == "cd":
        return len(words) == 2 and bool(QUIET_WORD.fullmatch(words[1]))
    return bool(rest) and rest[0] in QUIET_GIT_COMMANDS and all(
        w in QUIET_OPTIONS or QUIET_WORD.fullmatch(w) for w in rest[1:])


def plain_commands(text: str, powershell: bool) -> list[tuple[list, tuple | None]] | None:
    """The commands of text, a command line with a line break added, when all of it is plain (PLAIN) and every
    shell can parse it: for each command the places of its words and the place of the body of its heredoc. None
    when the text holds more than printable ASCII and line breaks, a piece is not plain, a heredoc does not end
    (bash reads the body of <<'TAG' as it is, up to the first line that is the tag alone), ; && || or <<'TAG' does
    not follow a command, or the text ends in && or ||. A shell that reads its commands line by line (bash -i,
    powershell -Command -) goes on after a line it cannot parse and runs the next lines, also the body of a heredoc
    or of a here-string, as commands. Windows PowerShell 5.1 cannot parse && and ||, so in PowerShell they are plain
    only in a command of one line."""
    found, words, ends, pos = [], [], [], 0
    if UNPLAIN.search(text):
        return None
    while pos < len(text):
        m = PLAIN[powershell].match(text, pos)
        kind, pos = (m.lastgroup, m.end()) if m else ("", len(text))
        stop = text.find("\n" + m["tag"] + "\n", pos - 1) if kind == "doc" else pos
        if not m or stop < 0 or (kind in ("end", "doc") and not words and m[0] != "\n"):
            return None
        if kind == "word":
            words.append(m.span())
        elif kind != "blank" and words:
            found.append((words, (pos, stop + 1) if kind == "doc" else None))
            ends.append(m[0])
            words = []
        pos = stop + len(m["tag"]) + 2 if kind == "doc" else pos
    chained = {"&&", "||"} & set(ends)
    return None if chained and (ends[-1] in chained or powershell and "\n" in text[:-1]) else found


def message_values(words: list[str], powershell: bool) -> list[int] | None:
    """Which words of a git or gh message command (message_command) are message text: a word in single quotes, or a
    here-string, of several words. None for any other command, and when a quoted word does not follow -m, -am,
    --message, -b, --body, -t, or --title, or starts with - : git and gh give an option that takes a value the next
    argument whatever it is, so in -m -m '-nm text' the first -m takes the second one and the quoted word is read
    as the options -n and -m. An argument that does not start with - is never an option. A value of one word stays:
    it may be a name that a rule reads (git tag -F -m 'v1.0.0'); no rule reads a value of several words, and no tag
    or branch has white space. In PowerShell a quoted word of one word is not plain: PowerShell drops an empty
    string, and after the string '--%' it hands the rest of the line to the program as typed, the next message as
    several arguments."""
    quoted = {n: word.strip("'@ \n") for n, word in enumerate(words) if "'" in word}
    several = [n for n, value in quoted.items() if len(value.split()) > 1]
    if (not message_command(words) or powershell and len(several) < len(quoted)
            or any(words[n - 1] not in MESSAGE_FLAGS or value.startswith("-") for n, value in quoted.items())):
        return None
    return several


def text_places(text: str, found: list, powershell: bool) -> list[tuple[int, int, str]] | None:
    """What message_free takes out of a plain command line, as (start, end, what stands there instead): '' for the
    message values of its message commands (message_values), nothing for the body of a heredoc that such a command
    reads with -F - or --body-file -. None, so nothing is taken out, when another command is not quiet
    (quiet_command): it could run the text, store it, or rename git; or when a heredoc feeds another command."""
    cuts = []
    for words, body in found:
        raw = [text[start:end] for start, end in words]
        values = message_values(raw, powershell)
        if values is None and not quiet_command(raw) or body and (values is None or "-" not in raw):
            return None
        cuts += [(*words[n], "''") for n in values or []] + ([(*body, "")] if body else [])
    return cuts


def message_free(command: str, powershell: bool = False) -> str:
    """command without the text that only names a command: what bash, or PowerShell, hands to git or GitHub as a
    message in single quotes, or as the quoted heredoc of -F -. It is taken out only of a command line in which no
    shell expands anything: all of it plain (plain_commands) and made of message commands and quiet ones
    (text_places). Any other command line comes back as it is, so every check reads all of it."""
    text = command + "\n"
    found = plain_commands(text, powershell)
    cuts = text_places(text, found, powershell) if found else None
    out, last = [], 0
    for start, end, instead in sorted(cuts or []):
        out += [text[last:start], instead]
        last = end
    return "".join(out) + command[last:]


def check_tool(command: str, tool: str, cwd: str | None) -> str | None:
    """The command of a harness tool, checked without the text that only names a command (message_free) as the
    shell of the tool reads it: bash for Bash, PowerShell for PowerShell. For any other tool, and under Codex
    (SDLC_PLATFORM=codex, set by its hook command), which calls its shell tool Bash also where it runs PowerShell,
    text is taken out only where both shells read the line alike. A refusal of a command with a message in double
    quotes (HINTED) says how to pass text instead."""
    named = os.environ.get("SDLC_PLATFORM") != "codex" and tool in POWERSHELL_TOOLS | {"Bash", "bash"}
    shells = [tool in POWERSHELL_TOOLS] if named else [False, True]
    texts = {message_free(command, shell) for shell in shells}
    reason = check_command(texts.pop() if len(texts) == 1 else command, cwd)
    return f"{reason} {QUOTE_HINT}" if reason and HINTED.search(command) else reason


def evaluate(payload: dict, only_write: list[str] | None) -> str | None:
    tool = payload.get("tool_name") or payload.get("toolName") or ""
    tool_input = payload.get("tool_input") or payload.get("toolArgs") or {}
    if isinstance(tool_input, str):
        try:
            tool_input = json.loads(tool_input)
        except ValueError:
            tool_input = {"command": tool_input}
    if not isinstance(tool_input, dict):
        return None
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.environ.get("FACTORY_PROJECT_DIR")
                or payload.get("cwd") or ".")
    if tool in FILE_TOOLS:
        for path in file_paths(tool_input):
            reason = check_file(path, root, only_write)
            if reason:
                return reason
        return None
    command = tool_input.get("command", "")
    if tool in SHELL_TOOLS or command:
        # without a payload cwd, paths are read from the hook's own working folder (as root above)
        return check_tool(str(command), tool, payload.get("cwd") or os.getcwd()) if command else None
    return None


def refuse(message: str) -> None:
    """Refuse the tool call and end the process: the reason on stderr and exit 2, which Claude Code, Codex, and
    Factory Droid read. GitHub Copilot shows the agent only the decision a preToolUse hook prints on stdout, so under
    SDLC_PLATFORM=copilot (set by .github/hooks/sdlc.json) the same reason also goes there, as one JSON object.
    json.dumps keeps it ASCII, so no console code page can break it."""
    print(message, file=sys.stderr)
    if os.environ.get("SDLC_PLATFORM") == "copilot":
        print(json.dumps({"permissionDecision": "deny", "permissionDecisionReason": message}))
    sys.exit(2)


def main() -> None:
    argv = sys.argv[1:]
    only_write = None
    if argv[:1] == ["--only-write"]:
        only_write, argv = argv[1:], []
    if argv:
        reason = check_command(" ".join(argv))
    else:
        try:
            # The payload is UTF-8 whatever the locale is; utf-8-sig drops the byte order mark that Windows PowerShell
            # 5.1 puts first when the console code page is 65001. Bytes that are not UTF-8 are a ValueError as well.
            payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        except ValueError:
            refuse("Blocked by factory guard: unreadable hook payload.")
        reason = evaluate(payload if isinstance(payload, dict) else {}, only_write)
    if reason:
        ask = "" if TEXT_MATCH in reason else (" If this is required, add a Q-### entry to .sdlc/decisions-pending.md "
                                               "and continue with work that does not depend on it.")
        refuse(f"Blocked by factory guard: {reason}.{ask}")
    sys.exit(0)


def watchdog(seconds: float) -> None:
    """Refuse when the check is still running after seconds (fail closed): a harness lets the call through when its
    hook times out. A Python thread gets no turn while one long regex call runs, so a second later faulthandler ends
    the process from its own C thread with exit 1 (and a traceback of the slow line on stderr), which hook.sh,
    hook.ps1, and hook.py turn into a refusal. Started only for the hook process, never on import."""
    def expire() -> None:
        try:
            try:
                refuse(f"Blocked by factory guard: {HUMAN_BUDGET}.")
            finally:  # refuse() ends only this thread
                sys.stdout.flush()
        finally:
            os._exit(2)  # whatever the streams did: exit 2 refuses the call

    faulthandler.dump_traceback_later(seconds + 1, exit=True)
    timer = threading.Timer(seconds, expire)
    timer.daemon = True
    timer.start()


if __name__ == "__main__":
    watchdog(BUDGET_SECONDS)
    main()
