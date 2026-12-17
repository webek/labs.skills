"""Guard decisions kept as data (TASK-412): each file in guard_cases/ lists commands with the guard's answer.

A file is {"spec", "about", "folders"?, "groups": [...]}; folders are made under the fixture root first. A group is
{"want": "allow" or "refuse", "commands": [...]} and may have: "says", text the reason holds; "via", "command"
(default: check_command), "tool" (evaluate for the harness tool named in "tool"), or "file" (evaluate for the Edit
tool; the command is a path under the root); "cwd": false, a check without a working folder; "branch", the
current branch (default fix/x, "" for none). In a command {root} is the fixture root and {msys} its Git Bash
form. The keys "about", "from", "project", and "why" are notes for people."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tools import REPO, ToolTestCase  # noqa: E402  (test_tools puts REPO/sdlc/tools first on sys.path)

CASES = Path(__file__).resolve().parent / "guard_cases"


class GuardCaseTests(ToolTestCase):
    def reason(self, guard, group: dict, command: str) -> str | None:
        """The guard's answer for one command of a group."""
        root = self.root.resolve().as_posix()
        msys = re.sub(r"^([A-Za-z]):", lambda m: "/" + m[1].lower(), root)
        text = command.replace("{root}", root).replace("{msys}", msys)
        via = group.get("via", "command")
        if via == "command":
            return guard.check_command(text, str(self.root) if group.get("cwd", True) else None)
        tool_input = {"file_path": str(self.root / text)} if via == "file" else {"command": text}
        payload = {"tool_name": group.get("tool", "Edit"), "tool_input": tool_input, "cwd": str(self.root)}
        return guard.evaluate(payload, None)

    def check_group(self, guard, name: str, group: dict) -> None:
        with mock.patch.object(guard, "current_branch", return_value=group.get("branch", "fix/x")):
            for command in group["commands"]:
                with self.subTest(file=name, command=command):
                    reason = self.reason(guard, group, command)
                    if group["want"] == "allow":
                        self.assertIsNone(reason)
                    else:
                        self.assertIsNotNone(reason)
                        self.assertIn(group.get("says", ""), reason)

    def test_every_recorded_decision(self) -> None:
        import guard_command
        # A copy's tests must read the copy's guard, never the guard of another checkout on sys.path (TASK-412).
        own = REPO / "sdlc" / "tools" / "guard_command.py"
        self.assertEqual(Path(guard_command.__file__).resolve(), own.resolve())
        (self.root / ".git").mkdir()
        files = sorted(CASES.glob("*.json"))
        self.assertTrue(files, "no case files")
        with mock.patch.dict(os.environ, {"SDLC_PLATFORM": "", "CLAUDE_PROJECT_DIR": str(self.root)}):
            for path in files:
                data = json.loads(path.read_text(encoding="utf-8"))
                for folder in data.get("folders", []):
                    (self.root / folder).mkdir(parents=True, exist_ok=True)
                for group in data["groups"]:
                    self.check_group(guard_command, path.name, group)
