#!/usr/bin/env python3
"""Block shell commands from the AGENTS.md "Never" list (one-way doors).

Reads a PreToolUse hook payload (JSON with tool_input.command) from stdin, or a command
from argv for manual testing. Exit 2 blocks the command and explains why on stderr.
"""
from __future__ import annotations

import json
import re
import sys

RULES: list[tuple[str, str]] = [
    (r"\bgit\s+push\b.*\s(--force(?!-with-lease)|-f)\b", "plain force-push is not allowed; use --force-with-lease on your own work branch"),
    (r"\bgit\s+push\b(?=.*--force-with-lease)"
     r"(?!.*\b(feat|fix|refactor|perf|test|docs|build|ci|chore|spike|phase|release|hotfix)/[\w.-]+)",
     "force-with-lease is only allowed when pushing an explicit work branch (sdlc/standards/git.md); "
     "it is blocked with no branch given or against main/develop"),
    (r"\bgit\s+push\b.*[\s:+](main|master)(\s|$)", "pushing to main is reserved for humans"),
    (r"\bgit\s+push\b.*--delete\b", "deleting remote branches needs a human"),
    (r"\bgh\s+repo\s+delete\b", "deleting repositories is a one-way door"),
    (r"\bgh\s+pr\s+merge\b.*--admin\b", "bypassing branch protection is not allowed"),
    (r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f?\s+(/|~|\$HOME|\.git)(\s|$)", "destructive delete outside the workspace or of .git"),
    (r"\b(terraform|tofu)\s+(apply|destroy)\b", "infrastructure changes run only from CI after gate approval"),
    (r"\bpulumi\s+(up|destroy)\b", "infrastructure changes run only from CI after gate approval"),
    (r"\bkubectl\s+(delete|drain)\b", "cluster changes need a human"),
    (r"\baz\s+group\s+delete\b|\baws\s+\S+\s+delete-|\bgcloud\s+.*\bdelete\b", "deleting cloud resources is a one-way door"),
    (r"(?i)\bdrop\s+(database|schema)\b", "dropping databases is a one-way door"),
    (r"\b(npm|pnpm|yarn)\s+publish\b|\bdotnet\s+nuget\s+push\b|\btwine\s+upload\b|\bcargo\s+publish\b",
     "publishing packages is an external commitment"),
]


def check(command: str) -> str | None:
    for pattern, reason in RULES:
        if re.search(pattern, command):
            return reason
    return None


def main() -> None:
    if len(sys.argv) > 1:
        command = " ".join(sys.argv[1:])
    else:
        try:
            payload = json.load(sys.stdin)
        except json.JSONDecodeError:
            sys.exit(0)
        command = (payload.get("tool_input") or {}).get("command", "")
    reason = check(command)
    if reason:
        print(f"Blocked by factory guard: {reason}. If this is required, add a Q-### entry to "
              ".sdlc/decisions-pending.md and continue with work that does not depend on it.", file=sys.stderr)
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()
