#!/usr/bin/env python3
"""Validate commit messages, PR titles, and branch names against sdlc/standards/git.md.

  git_lint.py commit <message-file> [--bot]   used by the commit-msg hook and CI
  git_lint.py title "<pr title>" [--bot]      used by CI for pull requests
  git_lint.py branch [<name>]         current branch when name is omitted
  git_lint.py release-body <file>     a PR to release/* names its counterpart on main

The collaboration profile (.sdlc/flow.json, see flow.py) decides whether every PR title needs a
ticket ID (team) or only feat/fix/refactor/perf/test (solo), and which company ticket IDs
(e.g. ABC-123) count next to the factory IDs.

--bot is for Dependabot PRs (CI passes it only when the PR author is dependabot[bot] on a
dependabot/ branch): the bot writes the header ("build(deps): Bump the nuget-minor-patch group in
/backend with 7 updates", often over 72 characters), has no ticket ID, and puts the update metadata
in the body. NuGet headers have no scope ("build: Bump coverlet.collector from 6.0.4 to 10.1.0").
Type, scope syntax and no trailing period still apply; the subject starts lowercase, except that the
bot's own capital "Bump" is accepted (any other capital start still fails).
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow  # noqa: E402

TYPES = "feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert"
HEADER = re.compile(rf"^(?P<type>{TYPES})(?:\((?P<scope>[a-z0-9][a-z0-9-]*)\))?(?P<bang>!)?: (?P<subject>.+)$")
NEEDS_ID = {"feat", "fix", "refactor", "perf", "test"}
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+){0,4}"
SKIP_PREFIXES = ("Merge ", "Revert \"", "fixup! ", "squash! ", "amend! ")
EXEMPT_BRANCHES = re.compile(r"^(?:dependabot|renovate)/")


def ticket() -> str:
    return flow.ticket_regex()


def branch_rules() -> list[re.Pattern]:
    t = ticket()
    return [
        re.compile(rf"^(?:feature|fix|hotfix)/{t}-{SLUG}$"),
        re.compile(r"^backport/\d+-to-release/\d+\.\d+$"),
        re.compile(r"^release/\d+\.\d+$"),
        re.compile(r"^main$"),
    ]


def lint_header(header: str, full: str, every_type_needs_id: bool = False, bot: bool = False) -> list[str]:
    if header.startswith(SKIP_PREFIXES):
        return []
    m = HEADER.match(header)
    if not m:
        return [f"header must be '<type>(<scope>): <subject>' with type in [{TYPES}]: {header!r}"]
    errors = []
    if len(header) > 72 and not bot:
        errors.append(f"header is {len(header)} chars; max 72")
    subject = m["subject"]
    id_re = re.compile(rf"\b{ticket()}\b")
    bot_bump = bot and subject.startswith("Bump ")  # Dependabot capitalises its verb
    if subject[0].isupper() and not id_re.match(subject) and not bot_bump:
        errors.append("subject must start with a lowercase letter")
    if subject.endswith("."):
        errors.append("subject must not end with a period")
    needs_id = (m["type"] in NEEDS_ID or every_type_needs_id) and not bot
    if needs_id and not id_re.search(full):
        errors.append(f"'{m['type']}' must reference a ticket ID (e.g. [UC-012] or 'Refs: UC-012')")
    return errors


def lint_commit(path: str, bot: bool = False) -> list[str]:
    lines = [ln for ln in Path(path).read_text(encoding="utf-8").splitlines() if not ln.startswith("#")]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return ["empty commit message"]
    # Work-branch commits are squashed into the PR title, which carries the team rule
    # "a ticket in every title"; commits keep the base rule.
    errors = lint_header(lines[0], "\n".join(lines), bot=bot)
    if len(lines) > 1 and lines[1].strip():
        errors.append("leave a blank line between header and body")
    long = [i + 1 for i, ln in enumerate(lines[2:], start=2)
            if len(ln) > 100 and not ln.startswith("http") and not bot]
    if long:
        errors.append(f"body lines longer than 100 chars: {long}")
    return errors


def lint_branch(name: str | None) -> list[str]:
    if not name:
        name = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                              capture_output=True, text=True, check=False).stdout.strip()
    if name in ("HEAD", "") or EXEMPT_BRANCHES.match(name):
        return []
    if any(rule.match(name) for rule in branch_rules()):
        return []
    return [f"branch name {name!r} does not match sdlc/standards/git.md "
            "(feature/UC-012-password-reset, fix/BUG-031-login-timeout, hotfix/BUG-040-invoice, "
            "release/1.4; the ticket ID is required)"]


ON_MAIN = re.compile(r"^\s*[-*]?\s*On main:\s*(?P<v>.*)$", re.M | re.I)


def lint_release_body(path: str) -> list[str]:
    """A PR to release/* names the same fix on main (#123) or says why it does not apply (n/a: ...)."""
    text = re.sub(r"<!--.*?-->", "", Path(path).read_text(encoding="utf-8"), flags=re.S)  # template hints
    m = ON_MAIN.search(text)
    value = m["v"].strip() if m else ""
    if re.search(r"#\d+|https://\S+/pull/\d+", value) or re.match(r"(?i)n/?a\b\s*[:,-]?\s*\S{3,}", value):
        return []
    return ["a PR to release/* fills 'On main:' with the PR of the same fix on main (#123) "
            "or 'n/a: <reason>' (sdlc/standards/git.md, rule 4)"]


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in ("commit", "title", "branch", "release-body"):
        sys.exit(__doc__)
    bot = "--bot" in sys.argv[2:]
    args = [a for a in sys.argv[2:] if a != "--bot"]
    kind, arg = sys.argv[1], (args[0] if args else None)
    if kind == "release-body":
        if not arg:
            sys.exit("usage: git_lint.py release-body <pr-body-file>")
        errors = lint_release_body(arg)
    elif kind == "commit":
        if not arg:
            sys.exit("usage: git_lint.py commit <message-file>")
        errors = lint_commit(arg, bot)
    elif kind == "title":
        errors = lint_header(arg or "", arg or "", flow.load()["ticket_in_every_title"], bot)
    else:
        errors = lint_branch(arg)
    if errors:
        print(f"{kind} check failed (see sdlc/standards/git.md):", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)
    print(f"{kind} ok")


if __name__ == "__main__":
    main()
