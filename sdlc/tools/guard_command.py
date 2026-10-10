#!/usr/bin/env python3
"""Block agent actions from the AGENTS.md "Never" list and actions reserved for humans.

Claude Code PreToolUse hook (via sdlc/tools/hook.sh guard). Reads the hook payload from stdin:
  Bash / PowerShell          tool_input.command is parsed command by command
  Edit / Write / MultiEdit   tool_input.file_path is checked against files only tools or humans write
Manual test:  guard_command.py "<command>"
Scoped write: guard_command.py --only-write <prefix>...  (frontmatter hook of a subagent that may
              write only some documents, e.g. the security-auditor)
Exit 2 blocks the action and explains why on stderr.

This is defense in depth. The real controls are the GitHub rulesets and environments set up by
sdlc/tools/github_setup.py: nothing reaches main, release/*, a v* tag, or production without them.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

PROTECTED_BRANCH = re.compile(r"^(?:main|master|develop|release/.+)$")
WORK_BRANCH = re.compile(r"^(?:feature|fix|hotfix|backport)/\S+$")
RELEASE_TAG = re.compile(r"^v\d")
TOKEN = re.compile(r"""&&|\|\||[;|&\n`]|(?:[^\s;|&"'`]|"(?:\\.|[^"\\])*"|'[^']*')+""")
SEPARATORS = {"&&", "||", ";", "|", "&", "\n", "`"}
WRAPPERS = {"sudo", "env", "nohup", "time", "command", "exec", "xargs", "nice", "call", "&", "."}
SHELLS = {"bash", "sh", "zsh", "dash", "pwsh", "powershell", "pwsh.exe", "powershell.exe", "cmd", "cmd.exe"}
GIT_GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
DANGEROUS_TARGETS = re.compile(r"^(?:/|~|~/|\$HOME|\$env:USERPROFILE|\.|\./|\.\.|\.\./?|\*|\./\*|\.git/?|[A-Za-z]:[\\/]?|/[a-z]/?)$")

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
    (".sdlc/events/", "use sdlc/tools/events.py emit"),
    ("docs/traceability.md", "generated: python sdlc/tools/trace_check.py --write"),
    ("docs/00-discovery/sources.md", "generated: python sdlc/tools/context.py register"),
    (".factory/", "generated: python sdlc/tools/sync_adapters.py"),
    (".github/agents/", "generated: python sdlc/tools/sync_adapters.py"),
    (".github/hooks/", "generated from .claude/settings.json: python sdlc/tools/sync_adapters.py"),
    (".claude/settings.json", "hooks and permissions are changed by humans"),
    ("backlog/tasks/", "use the backlog CLI (sdlc/standards/backlog.md)"),
    ("backlog/completed/", "use the backlog CLI (sdlc/standards/backlog.md)"),
]
SECRET_FILE = re.compile(r"(^|/)\.env(\.(?!example$)[^/]*)?$")


def tokens(command: str) -> list[str]:
    out = []
    for t in TOKEN.findall(command):
        if t not in SEPARATORS and len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
            t = t[1:-1]
        out.append(t)
    return out


def segments(command: str) -> list[list[str]]:
    segs, cur = [], []
    for t in tokens(command):
        if t in SEPARATORS:
            if cur:
                segs.append(cur)
            cur = []
        else:
            if t[:1] in ("(", "`", "{") or t.startswith("$("):
                if cur:  # a subshell or command substitution starts a new command
                    segs.append(cur)
                cur = []
            cur.append(t.lstrip("($`{").rstrip(")`}"))
    if cur:
        segs.append(cur)
    return [[t for t in s if t] for s in segs if any(s)]


def strip_wrappers(seg: list[str]) -> list[str]:
    i = 0
    while i < len(seg) and (seg[i] in WRAPPERS or re.match(r"^\$?[A-Za-z_][A-Za-z0-9_:]*=", seg[i])):
        i += 1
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


def check_git(args: list[str], cwd: str | None) -> str | None:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] in GIT_GLOBAL_WITH_VALUE:
            if args[i] == "-c" and i + 1 < len(args) and args[i + 1].lower().startswith("core.hookspath"):
                return "git hooks stay at sdlc/hooks"
            i += 1
        i += 1
    if i >= len(args):
        return None
    sub, rest = args[i], args[i + 1:]
    flags = [a for a in rest if a.startswith("-")]
    plain = [a for a in rest if not a.startswith("-")]
    if "--no-verify" in flags or (sub == "commit" and "-n" in flags):
        return "skipping git hooks (--no-verify) is not allowed"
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


def check_segment(seg: list[str], cwd: str | None, depth: int = 0) -> str | None:
    seg = strip_wrappers(seg)
    if not seg:
        return None
    exe = PurePosixPath(seg[0].replace("\\", "/")).name.lower()
    args = seg[1:]
    if exe in SHELLS and depth < 3:
        for i, a in enumerate(args):
            if a.lower() in ("-c", "-command", "/c", "-encodedcommand") and i + 1 < len(args):
                if a.lower() == "-encodedcommand":
                    return "encoded PowerShell commands cannot be checked"
                return check_command(" ".join(args[i + 1:]), cwd, depth + 1)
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


def check_command(command: str, cwd: str | None = None, depth: int = 0) -> str | None:
    for pattern, reason in PATTERNS:
        if re.search(pattern, command):
            return reason
    for seg in segments(command):
        reason = check_segment(seg, cwd, depth)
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


def check_file(path: str, root: Path, only_write: list[str] | None = None) -> str | None:
    rel = relative(path, root)
    if only_write is not None and not any(rel == w or rel.startswith(w.rstrip("/") + "/") for w in only_write):
        return f"this role may write only: {', '.join(only_write)}"
    for prefix, reason in TOOL_ONLY_FILES:
        if rel == prefix or (prefix.endswith("/") and rel.startswith(prefix)):
            return f"{rel} is not edited directly: {reason}"
    if SECRET_FILE.search(rel):
        return "never write .env files (only .env.example)"
    return None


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
        return check_command(str(command), payload.get("cwd")) if command else None
    return None


def main() -> None:
    argv = sys.argv[1:]
    only_write = None
    if argv[:1] == ["--only-write"]:
        only_write, argv = argv[1:], []
    if argv:
        reason = check_command(" ".join(argv))
    else:
        try:
            payload = json.load(sys.stdin)
        except ValueError:
            print("Blocked by factory guard: unreadable hook payload.", file=sys.stderr)
            sys.exit(2)
        reason = evaluate(payload if isinstance(payload, dict) else {}, only_write)
    if reason:
        print(f"Blocked by factory guard: {reason}. If this is required, add a Q-### entry to "
              ".sdlc/decisions-pending.md and continue with work that does not depend on it.", file=sys.stderr)
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()
