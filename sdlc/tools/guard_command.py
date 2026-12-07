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
WRAPPERS = {"sudo", "env", "nohup", "time", "command", "exec", "xargs", "nice", "call", "&", "."}
SHELLS = {"bash", "sh", "zsh", "dash", "pwsh", "powershell", "pwsh.exe", "powershell.exe", "cmd", "cmd.exe"}
GIT_GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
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
PYTHON = re.compile(r"^(?:python[\d.]*|py|pypy[\d.]*)(?:\.exe)?$")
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

# Whole-command patterns for tools without structured parsing here.
PATTERNS: list[tuple[str, str]] = [
    (r"\b(terraform|tofu)\s+(apply|destroy)\b", "infrastructure changes run only from CI after gate approval"),
    (r"\bpulumi\s+(up|destroy)\b", "infrastructure changes run only from CI after gate approval"),
    (r"\bkubectl\s+(delete|drain)\b", "cluster changes need a human"),
    (r"\baz\s+group\s+delete\b|\baws\s+\S+\s+delete-|\bgcloud\s+.*\bdelete\b", "deleting cloud resources is a one-way door"),
    (r"(?i)\bdrop\s+(database|schema)\b", "dropping databases is a one-way door"),
    (r"\b(npm|pnpm|yarn)\s+publish\b|\bdotnet\s+nuget\s+push\b|\btwine\s+upload\b|\bcargo\s+publish\b",
     "publishing packages is an external commitment"),
    (r"SDLC_ALLOW_MAIN_PUSH", "the main-push escape hatch is for humans only"),
    (r"SDLC_SPEC_GATE", "the spec gate is switched off only by a person, when starting the harness"),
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


def check_writes(exe: str, args: list[str], cwd: str | None = None) -> str | None:
    """A write verb at the command position whose argument is a decision file, the answer store, a planted program,
    or harness configuration. A copy or move writes its named destination, else every word after the first (a value
    like -ErrorAction Stop or /Y may follow the destination; with -rt <folder> the first word too, and every word
    of rsync, whose options name files it writes: --log-file=x, --write-batch x); a rename writes in the
    source's folder; copy_config adds what else it does. More than PAIR_LIMIT destination and source pairs
    are refused unchecked (fail closed). A copy, move, or link onto a harness folder that is not there yet would make
    its source that folder (missing_folder)."""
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
    return None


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
    """The commands that words, the output of lex() or of braces(), make up: (separator before it, raw words)."""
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
            cur, sep = [], t
            continue
        if t[:1] in ("(", "{") or t.startswith("$("):  # an unquoted subshell or substitution starts a command
            if cur:
                segs.append((sep, cur))
            cur, sep = [], ""
            t = t.lstrip("($`{")
        if t[-1:] in (")", "}"):
            t = t.rstrip(")`}")
        if t:
            cur.append(t)
    if cur:
        segs.append((sep, cur))
    return segs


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
    """Drop wrappers that run another command: sudo, env, timeout 60, uv run, npx, poetry run, ..."""
    i = 0
    while i < len(seg):
        t, name = seg[i], name_of(seg[i])
        nxt = name_of(seg[i + 1]) if i + 1 < len(seg) else ""
        if t in WRAPPERS or re.match(r"^\$?[A-Za-z_][A-Za-z0-9_:]*=", t):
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
        else:
            break
    return seg[i:]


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
    i, base = 0, cwd  # base: where git mv and git rm read their paths from (git -C <folder>)
    while i < len(args) and args[i].startswith("-"):
        if args[i] in GIT_GLOBAL_WITH_VALUE:
            if args[i] == "-c" and i + 1 < len(args) and args[i + 1].lower().startswith("core.hookspath"):
                return "git hooks stay at sdlc/hooks"
            if args[i] == "-C" and i + 1 < len(args):
                base = os.path.join(base or "", os.path.expanduser(args[i + 1]))
            i += 1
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
    if sub != "push":
        return None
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


def check_gh(args: list[str]) -> str | None:
    if len(args) < 2:
        return None
    group, action, rest = args[0], args[1], args[2:]
    if group == "api":
        rest = args[1:]
    if group == "repo" and action in ("delete", "archive", "rename", "edit"):
        return "repository settings and deletion are one-way doors for humans"
    if group == "pr" and action == "merge":
        if "--admin" in rest:
            return "bypassing branch protection is not allowed"
        if {"--merge", "-m", "--rebase", "-r"} & set(rest):
            return "pull requests are squash-merged only (gh pr merge --squash --auto)"
    if group == "pr" and action == "review" and {"--approve", "-a"} & set(rest):
        return "agents never approve pull requests; the reviewer subagent posts a comment and the sdlc/review status"
    if group == "release" and action in ("create", "delete", "edit"):
        return "GitHub Releases are created by the 'release-tag' workflow"
    if group in ("secret", "variable", "ruleset") and action in ("set", "delete", "create", "edit"):
        return "secrets, variables, and rulesets are managed by humans"
    if group == "workflow" and action == "run" and any(re.search(r"release-tag|deploy-prod", a) for a in rest):
        return "releases and production deployments are triggered by humans"
    if group == "api":
        has_fields = bool({"-f", "-F", "--field", "--raw-field", "--input"} & set(rest))
        method = next((rest[i + 1] for i, a in enumerate(rest[:-1]) if a in ("-X", "--method")),
                      "POST" if has_fields else "GET").upper()
        path = next((a for a in rest if not a.startswith("-")), "")
        if method != "GET" and re.search(r"rulesets|environments|protection|collaborators|/hooks|/keys|secrets|"
                                         r"variables|/teams|/merges|git/refs|/actions/permissions", path):
            return "changing repository protection, access, refs, or secrets through the API is for humans"
    return None


def check_rm(args: list[str], powershell: bool) -> str | None:
    flags = "".join(a.lstrip("-").lower() for a in args if a.startswith("-"))
    recursive = ("r" in flags or "recurse" in flags) if not powershell else "recurse" in flags
    if not recursive and not powershell:
        return None
    for target in (a for a in args if not a.startswith("-")):
        if DANGEROUS_TARGETS.match(target.rstrip("\\")) or target.rstrip("/\\").endswith(".git"):
            return f"recursive delete of '{target}' (workspace, home, root, or .git) is not allowed"
    return None


PYTHON_VALUE_OPTIONS = {"-X", "-W", "-Q"}
POWERSHELLS = {"pwsh", "powershell", "pwsh.exe", "powershell.exe"}


def python_target(args: list[str]) -> tuple[str, str, list[str]]:
    """(kind, value, rest) of a python command line: ("c", code), ("m", module), ("script", name), or ("stdin", "")."""
    i = 0
    while i < len(args):
        a = args[i]
        if a == "-c" and i + 1 < len(args):
            return "c", " ".join(args[i + 1:]), []
        if a == "-m" and i + 1 < len(args):
            return "m", args[i + 1].lower(), args[i + 2:]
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
            return check_code(value)
        name = value + ".py" if kind == "m" else value
    positional = next((a for a in rest if not a.startswith("-")), "")
    if name == "questions.py" and positional in ("answer", "submit", "discard"):
        return HUMAN_ANSWERS
    if name == "autopilot.py" and positional == "run" and "--dry-run" not in rest:
        return HUMAN_AUTOPILOT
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
    .github/copilot/settings*.json), also as gh copilot or npx @github/copilot@latest; copilot config KEY reads."""
    if exe in CLOBBER_VERBS:
        paths = [w for w in write_operands(args)[0] if "://" not in w or exe not in DOWNLOAD_VERBS]
        if exe == "dd":  # dd reads if=path and writes of=path
            paths = [w[3:] for w in paths if w.startswith("of=")]
        if any(guard_config(p, cwd=cwd, folders=True) for p in paths):
            return HUMAN_CONFIG
    if exe in ("gh", "gh.exe") and args[:1] == ["copilot"]:
        exe, args = "copilot", args[1:]
    if exe.split("@")[0] in COPILOT and "config" in args:
        rest = args[args.index("config") + 1:]
        values = [a for a in rest if not a.startswith("-")]
        if len(values) > 1 or any(a == "--" or a.split("=")[0] == "--rm" for a in rest):
            return HUMAN_CONFIG
    return None


def check_segment(raw: list[str], cwd: str | None, depth: int = 0) -> str | None:
    targets = redirect_targets(raw)
    if any(ANSWER_PATH.search(t) for t in targets):
        return HUMAN_FILES
    if any(planted(t) for t in targets if t):
        return HUMAN_PROGRAMS
    if any(guard_config(t, cwd=cwd) for t in targets if t):
        return HUMAN_CONFIG
    seg = strip_wrappers([w for w in (unquote(t) for t in raw) if w])
    if not seg:
        return None
    exe = name_of(seg[0])
    args = seg[1:]
    reason = check_writes(exe, args, cwd) or check_script(exe, args) or check_config(exe, args, cwd)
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
        return check_git(args, cwd)
    if exe in ("gh", "gh.exe"):
        return check_gh(args)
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
        for text in dict.fromkeys((opener, bash_quotes(opener))):
            plain = lex(text)
            for words in [plain] + brace_readings(plain):
                segs = (strip_wrappers([w for w in map(unquote, raw) if w]) for _, raw in word_segments(words))
                if any(seg and name_of(seg[0]) in SHELLS for seg in segs):
                    return True
    except OverflowError:
        return True
    return False


def check_command(command: str, cwd: str | None = None, depth: int = 0) -> str | None:
    reason = check_patterns(command)
    if reason:
        return reason
    command, bodies = split_heredocs(command)
    for opener, body in bodies:  # text fed to an interpreter is code; any other heredoc is data (a message)
        reason = check_code(body)
        if not reason and depth < 3 and shell_line(opener):
            reason = check_command(body, cwd, depth + 1)
        if reason:
            return reason
    for text in dict.fromkeys((command, bash_quotes(command))):  # as written, then as bash reads its quotes
        reason = check_text(text, cwd, depth)
        if reason:
            return reason
    return None


def check_text(command: str, cwd: str | None, depth: int) -> str | None:
    """One reading of a command line without its heredoc bodies: what its $(...) and backticks run, then its words."""
    if depth < 3:
        for inner in substitutions(command):
            reason = check_command(inner, cwd, depth + 1)
            if reason:
                return reason
    return check_words(lex(command), cwd, depth)


def check_words(plain: list[str], cwd: str | None, depth: int) -> str | None:
    """The words of a command line (lex) as written, as before, and with every brace list written out
    (brace_readings): bash makes several words of a list, so rm {x,.claude/settings.json} removes both files and
    {rm,-rf,.claude} is a command. The patterns read the written-out text too."""
    reason = check_segments(word_segments(plain), cwd, depth)
    if reason:
        return reason
    try:
        wides = brace_readings(plain)
    except OverflowError:  # too many words, or too long a word, to write out: refused unchecked (fail closed)
        return HUMAN_BRACES
    for wide in wides:
        reason = check_patterns(" ".join(wide)) or check_segments(word_segments(wide), cwd, depth)
        if reason:
            return reason
    return None


def check_segments(segs: list[tuple[str, list[str]]], cwd: str | None, depth: int) -> str | None:
    """The commands of one reading (check_words): each on its own (check_segment), and the text a pipe feeds into an
    interpreter as code."""
    for n, (sep, raw) in enumerate(segs):
        reason = check_segment(raw, cwd, depth)
        if reason:
            return reason
        if sep == "|" and n and depth < 3:  # text piped into an interpreter is code
            seg = strip_wrappers([w for w in (unquote(t) for t in raw) if w])
            if seg and reads_stdin(seg):
                prev = strip_wrappers([w for w in (unquote(t) for t in segs[n - 1][1]) if w])
                text = " ".join(prev[1:])
                reason = check_code(text) or check_command(text, cwd, depth + 1)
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
    for prefix, reason in TOOL_ONLY_FILES:
        if rel == prefix or (prefix.endswith("/") and rel.startswith(prefix)):
            return f"{rel} is not edited directly: {reason}"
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
        return check_command(str(command), payload.get("cwd") or os.getcwd()) if command else None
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
        refuse(f"Blocked by factory guard: {reason}. If this is required, add a Q-### entry to "
               ".sdlc/decisions-pending.md and continue with work that does not depend on it.")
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
