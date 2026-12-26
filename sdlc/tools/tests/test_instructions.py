"""The always-loaded instruction files stay small and keep the rules that no hook or standard repeats.

Run: python -m unittest discover -s sdlc/tools/tests -p test_instructions.py
AGENTS.md and CLAUDE.md go into the context of the main session and of almost every subagent, so each byte is paid for
at every start and read again on every model call.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
LIMITS = {"AGENTS.md": 16000, "CLAUDE.md": 1500}
# The Backlog.md CLI writes this block of CLAUDE.md itself and changes it with its versions, so it does not count.
CLI_BLOCK = re.compile(r"<!-- BACKLOG\.MD GUIDELINES START -->.*<!-- BACKLOG\.MD GUIDELINES END -->\n?", re.S)


def text(name: str) -> str:
    return (REPO / name).read_text(encoding="utf-8")  # universal newlines: a CRLF checkout measures the same


def section(name: str, heading: str) -> str:
    return text(name).split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


class InstructionFilesTests(unittest.TestCase):
    def test_size_limits(self) -> None:
        for name, limit in LIMITS.items():
            size = len(CLI_BLOCK.sub("", text(name)).encode("utf-8"))
            self.assertLessEqual(size, limit, f"{name} has {size} bytes, limit {limit}: move details to the standard "
                                              "or skill that owns the topic and link to it")

    def test_links_and_import_resolve(self) -> None:
        self.assertEqual(text("CLAUDE.md").splitlines()[0], "@AGENTS.md")
        for name in LIMITS:
            for target in re.findall(r"\]\(([^)#:]+)\)", text(name)):
                self.assertTrue((REPO / target).exists(), f"{name} links to {target}")

    def test_rules_that_need_no_other_file(self) -> None:
        never = section("AGENTS.md", "Never")
        for rule in ("Commit secrets", "Push to `main`", "Approve a pull request", "Delete data", "before gate G3",
                     "bypassPermissions", "one-way doors", "without a task spec"):
            self.assertIn(rule, never)
        stops = section("AGENTS.md", "Operating mode: autonomous")
        for stop in ("Discovery interview", "Gate G1, G2, G3", "one-way-door", "protected blocker"):
            self.assertIn(stop, stops)
        self.assertIn("**Verify, don't trust.**", section("AGENTS.md", "Non-negotiables"))
        self.assertIn("**Traceability.**", section("AGENTS.md", "Non-negotiables"))
        self.assertIn("do not work around it", section("AGENTS.md", "Hooks (all platforms)"))
        self.assertIn("`sdlc-factory` skill", section("AGENTS.md", "Start here"))


if __name__ == "__main__":
    unittest.main()
