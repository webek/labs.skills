"""Tests for sdlc/tools/changelog.py (changelog fragments, TA-270).

Each test copies the tools into a temporary git repository, because the tool resolves the
repository root from its own location.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "sdlc" / "tools"))

import changelog  # noqa: E402

CHANGELOG = """# Changelog

Intro.

## [Unreleased]

> old note

### Added

- Legacy added entry
  continued line.

### Fixed

- Legacy fixed entry.

## [0.1.0] - 2026-01-01

### Added

- First release.
"""


def fragment(kind: str = "Added", ids: str = "TA-1", body: str = "- Something (TA-1).") -> str:
    return f"---\ntype: {kind}\nids: {ids}\n---\n{body}\n"


class ParseTests(unittest.TestCase):
    def test_valid_fragment(self) -> None:
        f = changelog.parse_fragment("TA-270-a-b.md", fragment(ids="TA-270, UC-011"))
        self.assertEqual((f["type"], f["ids"], f["body"]), ("Added", ["TA-270", "UC-011"], "- Something (TA-1)."))

    def test_crlf_is_accepted(self) -> None:
        text = fragment().replace("\n", "\r\n")
        self.assertEqual(changelog.parse_fragment("TA-1-x.md", text)["type"], "Added")

    def test_rejections(self) -> None:
        bad = {
            "bad name": ("ta-1.md", fragment()),
            "no front matter": ("TA-1-x.md", "- text\n"),
            "unclosed": ("TA-1-x.md", "---\ntype: Added\nids: TA-1\n- text\n"),
            "unknown type": ("TA-1-x.md", fragment(kind="Deprecated")),
            "missing ids": ("TA-1-x.md", fragment(ids="")),
            "bad id": ("TA-1-x.md", fragment(ids="nope")),
            "unknown key": ("TA-1-x.md", "---\ntype: Added\nids: TA-1\nfoo: 1\n---\n- x\n"),
            "no bullets": ("TA-1-x.md", fragment(body="plain text")),
            "empty body": ("TA-1-x.md", fragment(body="")),
        }
        for label, (name, text) in bad.items():
            with self.subTest(label), self.assertRaises(changelog.FragmentError):
                changelog.parse_fragment(name, text)


class EvaluateTests(unittest.TestCase):
    def test_exempt_paths(self) -> None:
        for path in ("docs/a.png", "tasks/TASK-1.yaml", "tasks/TASK-1.guard.patch",
                     "backlog/tasks/x.md", "context/x.txt", ".sdlc/state.json",
                     "changes/unreleased/TA-1-x.md", "README.md", "mobile/docs/x.md", "CHANGELOG.md"):
            with self.subTest(path):
                self.assertTrue(changelog.is_exempt(path))
        for path in ("backend/src/A.cs", "sdlc/tools/x.py", ".github/workflows/ci.yml", "infra/x.yml",
                     "docs-site/app.ts", "run.sh", "src/tasks/a.py"):
            with self.subTest(path):
                self.assertFalse(changelog.is_exempt(path))

    def test_code_without_fragment_fails(self) -> None:
        ok, code, added = changelog.evaluate([("M", "backend/a.cs"), ("M", "docs/x.md")])
        self.assertEqual((ok, code, added), (False, ["backend/a.cs"], []))

    def test_code_with_new_fragment_passes(self) -> None:
        ok, _, added = changelog.evaluate([("M", "backend/a.cs"), ("A", "changes/unreleased/TA-1-x.md")])
        self.assertTrue(ok)
        self.assertEqual(added, ["changes/unreleased/TA-1-x.md"])

    def test_modified_or_deleted_fragment_does_not_count(self) -> None:
        for status in ("M", "D"):
            ok, _, _ = changelog.evaluate([("M", "backend/a.cs"), (status, "changes/unreleased/TA-1-x.md")])
            self.assertFalse(ok, status)

    def test_legal_documents_are_code(self) -> None:
        for path in ("docs/legal/terms-of-service.en.md", "docs/legal/privacy-policy.pl.md"):
            with self.subTest(path):
                self.assertFalse(changelog.is_exempt(path))
        self.assertTrue(changelog.is_exempt("docs/legal/README.png"))
        self.assertTrue(changelog.is_exempt("docs/03-architecture/legal.md"))
        ok, code, _ = changelog.evaluate([("M", "docs/legal/terms-of-service.en.md")])
        self.assertEqual((ok, code), (False, ["docs/legal/terms-of-service.en.md"]))

    def test_generated_agent_copies_are_exempt_like_their_md_originals(self) -> None:
        for path in (".claude/agents/developer.md", ".codex/agents/developer.toml",
                     ".github/agents/developer.agent.md"):
            with self.subTest(path):
                self.assertTrue(changelog.is_exempt(path))
        self.assertFalse(changelog.is_exempt(".codex/hooks.json"))

    def test_only_direct_children_with_a_valid_name_count(self) -> None:
        for path in ("changes/unreleased/sub/TA-9-x.md", "changes/unreleased/notes.md",
                     "changes/unreleased/TA-9-x.txt", "changes/TA-9-x.md"):
            with self.subTest(path):
                ok, _, added = changelog.evaluate([("M", "backend/a.cs"), ("A", path, "b1")])
                self.assertEqual((ok, added), (False, []))

    def test_pure_rename_of_a_fragment_is_not_new(self) -> None:
        old, new = "changes/unreleased/TA-1-x.md", "changes/unreleased/TA-1-y.md"
        ok, _, added = changelog.evaluate([("M", "backend/a.cs"), ("D", old, "b1"), ("A", new, "b1")])
        self.assertEqual((ok, added), (False, []))
        ok, _, added = changelog.evaluate([("M", "backend/a.cs"), ("D", old, "b1"), ("A", new, "b2")])
        self.assertEqual((ok, added), (True, [new]))

    def test_docs_and_board_only_pass(self) -> None:
        ok, code, _ = changelog.evaluate([("M", "docs/a.md"), ("M", "backlog/tasks/t.md"), ("M", "README.md")])
        self.assertTrue(ok)
        self.assertEqual(code, [])

    def test_empty_diff_passes(self) -> None:
        self.assertTrue(changelog.evaluate([])[0])


class ToolTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "sdlc").mkdir()
        shutil.copytree(REPO / "sdlc" / "tools", self.root / "sdlc" / "tools",
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
        (self.root / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8", newline="\n")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_tool(self, *args: str) -> tuple[int, str]:
        p = subprocess.run([sys.executable, str(self.root / "sdlc" / "tools" / "changelog.py"), *args],
                           cwd=self.root, capture_output=True, text=True, encoding="utf-8", timeout=60)
        return p.returncode, p.stdout + p.stderr

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def git(self, *args: str) -> str:
        p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                            "-c", "commit.gpgsign=false", *args],
                           cwd=self.root, capture_output=True, text=True, encoding="utf-8", check=True)
        return p.stdout.strip()


class NewTests(ToolTestCase):
    def test_creates_valid_fragment(self) -> None:
        rc, out = self.run_tool("new", "TA-5", "add-thing", "--type", "Fixed", "--ids", "UC-1,TA-5",
                                "--text", "Fixed the thing (TA-5).")
        self.assertEqual(rc, 0, out)
        text = (self.root / "changes" / "unreleased" / "TA-5-add-thing.md").read_text(encoding="utf-8")
        self.assertEqual(text, "---\ntype: Fixed\nids: TA-5, UC-1\n---\n- Fixed the thing (TA-5).\n")
        changelog.parse_fragment("TA-5-add-thing.md", text)

    def test_refuses_overwrite_and_bad_input(self) -> None:
        self.assertEqual(self.run_tool("new", "TA-5", "x", "--type", "Added")[0], 0)
        self.assertEqual(self.run_tool("new", "TA-5", "x", "--type", "Added")[0], 1)
        self.assertEqual(self.run_tool("new", "nope", "x", "--type", "Added")[0], 2)
        self.assertEqual(self.run_tool("new", "TA-5", "Bad Slug", "--type", "Added")[0], 2)
        self.assertEqual(self.run_tool("new", "TA-5", "y", "--type", "Other")[0], 2)


class AssembleTests(ToolTestCase):
    def add(self, name: str, kind: str, ids: str, body: str) -> None:
        self.write(f"changes/unreleased/{name}", fragment(kind, ids, body))

    def test_assembles_groups_dates_and_deletes(self) -> None:
        self.add("TA-2-b.md", "Added", "TA-2", "- Two.")
        self.add("TA-1-a.md", "Added", "TA-1", "- One.")
        self.add("TA-3-c.md", "Security", "TA-3", "- Three.")
        rc, out = self.run_tool("assemble", "--version", "1.2.3", "--date", "2026-10-16")
        self.assertEqual(rc, 0, out)
        text = (self.root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertFalse(list((self.root / "changes" / "unreleased").glob("*.md")))
        # Fragments first (sorted by file name), then the older hand-written entries; sections in Keep a Changelog order.
        expected = (
            "## [Unreleased]\n\n" + changelog.NOTE + "\n\n"
            "## [1.2.3] - 2026-10-16\n\n"
            "### Added\n\n- One.\n- Two.\n- Legacy added entry\n  continued line.\n\n"
            "### Fixed\n\n- Legacy fixed entry.\n\n"
            "### Security\n\n- Three.\n\n"
            "## [0.1.0] - 2026-01-01\n"
        )
        self.assertIn(expected, text)
        self.assertTrue(text.startswith("# Changelog\n\nIntro.\n\n## [Unreleased]"))
        self.assertTrue(text.endswith("- First release.\n"))
        self.assertNotIn("old note", text)

    def test_second_assemble_has_nothing_to_do(self) -> None:
        self.add("TA-1-a.md", "Added", "TA-1", "- One.")
        self.assertEqual(self.run_tool("assemble", "--version", "1.0.0")[0], 0)
        rc, out = self.run_tool("assemble", "--version", "1.0.1")
        self.assertEqual(rc, 1)
        self.assertIn("nothing to assemble", out)

    def test_ref_takes_only_fragments_present_in_that_ref(self) -> None:
        self.git("init", "-q", "-b", "main")
        self.add("TA-1-a.md", "Added", "TA-1", "- In the release.")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "cut")
        self.git("tag", "v1.0.0")
        self.add("TA-2-b.md", "Added", "TA-2", "- Merged to main after the cut.")  # in the tree, not in the tag
        rc, out = self.run_tool("assemble", "--version", "1.0.0", "--date", "2026-10-16", "--ref", "v1.0.0")
        self.assertEqual(rc, 0, out)
        text = (self.root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("- In the release.", text.split("## [0.1.0]")[0])
        self.assertNotIn("after the cut", text)
        self.assertEqual([p.name for p in (self.root / "changes" / "unreleased").glob("*.md")], ["TA-2-b.md"])
        # The next release takes what stayed.
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "assembled")
        self.git("tag", "v1.1.0")
        rc, out = self.run_tool("assemble", "--version", "1.1.0", "--date", "2026-11-01", "--ref", "v1.1.0")
        self.assertEqual(rc, 0, out)
        self.assertIn("## [1.1.0] - 2026-11-01\n\n### Added\n\n- Merged to main after the cut.\n",
                      (self.root / "CHANGELOG.md").read_text(encoding="utf-8"))

    def test_ref_for_a_patch_skips_fragments_main_already_assembled(self) -> None:
        self.git("init", "-q", "-b", "main")
        self.add("TA-1-a.md", "Added", "TA-1", "- Feature.")
        self.add("TA-3-fix.md", "Fixed", "TA-3", "- Backported fix.")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "release tree")
        self.git("tag", "v1.0.1")  # the tag tree still holds the 1.0.0 fragment TA-1 and the fix TA-3
        (self.root / "changes" / "unreleased" / "TA-1-a.md").unlink()  # main assembled TA-1 into 1.0.0 already
        rc, out = self.run_tool("assemble", "--version", "1.0.1", "--date", "2026-10-16", "--ref", "v1.0.1")
        self.assertEqual(rc, 0, out)
        text = (self.root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("- Backported fix.", text)
        self.assertNotIn("- Feature.", text)

    def test_ref_unknown_or_without_matching_fragments_is_an_error(self) -> None:
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "empty")
        self.add("TA-2-b.md", "Added", "TA-2", "- Later.")
        before = (self.root / "CHANGELOG.md").read_text(encoding="utf-8")
        rc, out = self.run_tool("assemble", "--version", "1.0.0", "--ref", "nope")
        self.assertEqual(rc, 1)
        self.assertIn("cannot read", out)
        self.assertEqual(self.run_tool("assemble", "--version", "1.0.0", "--ref", "HEAD", "--only", "TA-2")[0], 1)
        self.assertEqual((self.root / "CHANGELOG.md").read_text(encoding="utf-8"), before)
        self.assertTrue((self.root / "changes" / "unreleased" / "TA-2-b.md").exists())

    def test_subfolder_or_stray_file_in_the_folder_stops_assemble(self) -> None:
        self.add("TA-1-a.md", "Added", "TA-1", "- One.")
        self.write("changes/unreleased/sub/TA-9-x.md", fragment())
        self.assertEqual(self.run_tool("assemble", "--version", "1.0.0")[0], 1)
        self.assertTrue((self.root / "changes" / "unreleased" / "TA-1-a.md").exists())

    def test_existing_version_and_bad_version_are_rejected(self) -> None:
        self.add("TA-1-a.md", "Added", "TA-1", "- One.")
        self.assertEqual(self.run_tool("assemble", "--version", "0.1.0")[0], 1)
        self.assertEqual(self.run_tool("assemble", "--version", "v1")[0], 2)
        self.assertEqual(self.run_tool("assemble", "--version", "1.0.0", "--date", "16.10.2026")[0], 2)
        self.assertEqual(self.run_tool("assemble", "--version", "1.0.0", "--date", "2026-13-45")[0], 2)
        self.assertTrue((self.root / "changes" / "unreleased" / "TA-1-a.md").exists())

    def test_invalid_fragment_stops_assemble_untouched(self) -> None:
        self.write("changes/unreleased/TA-1-a.md", "- no front matter\n")
        before = (self.root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertEqual(self.run_tool("assemble", "--version", "1.0.0")[0], 1)
        self.assertEqual((self.root / "CHANGELOG.md").read_text(encoding="utf-8"), before)

    def test_only_assembles_selected_ids_and_keeps_the_rest(self) -> None:
        self.add("TA-1-a.md", "Fixed", "TA-1", "- One.")
        self.add("TA-10-b.md", "Added", "TA-10", "- Ten.")
        rc, out = self.run_tool("assemble", "--version", "0.1.1", "--date", "2026-10-16", "--only", "TA-1")
        self.assertEqual(rc, 0, out)
        text = (self.root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## [0.1.1] - 2026-10-16\n\n### Fixed\n\n- One.\n", text)
        self.assertNotIn("Ten.", text)
        self.assertIn("Legacy added entry", text.split("## [0.1.1]")[0])  # [Unreleased] untouched
        self.assertEqual([p.name for p in (self.root / "changes" / "unreleased").glob("*.md")], ["TA-10-b.md"])


class CheckTests(ToolTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.git("init", "-q", "-b", "main")
        self.write("src/app.py", "print(1)\n")
        self.write("docs/a.md", "a\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.git("switch", "-q", "-c", "feature/x")

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")

    def check(self, *extra: str) -> tuple[int, str]:
        return self.run_tool("check", "--base", "main", *extra)

    def test_code_without_fragment_fails(self) -> None:
        self.write("src/app.py", "print(2)\n")
        self.commit()
        rc, out = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("src/app.py", out)

    def test_code_with_fragment_passes(self) -> None:
        self.write("src/app.py", "print(2)\n")
        self.write("changes/unreleased/TA-1-x.md", fragment())
        self.commit()
        self.assertEqual(self.check()[0], 0)

    def test_docs_only_passes(self) -> None:
        self.write("docs/a.md", "b\n")
        self.write("backlog/tasks/t.md", "t\n")
        self.commit()
        self.assertEqual(self.check()[0], 0)

    def test_invalid_fragment_fails_even_for_docs_only(self) -> None:
        self.write("docs/a.md", "b\n")
        self.write("changes/unreleased/TA-1-x.md", "broken\n")
        self.commit()
        self.assertEqual(self.check()[0], 1)

    def test_bot_branch_is_exempt(self) -> None:
        self.write("src/app.py", "print(2)\n")
        self.commit()
        self.assertEqual(self.check("--branch", "dependabot/npm/x")[0], 0)

    def test_rename_of_another_prs_fragment_is_not_a_new_fragment(self) -> None:
        self.git("switch", "-q", "main")
        self.write("changes/unreleased/TA-7-other.md", fragment(ids="TA-7"))
        self.commit()
        self.git("switch", "-q", "feature/x")
        self.git("merge", "-q", "--ff-only", "main")
        self.git("mv", "changes/unreleased/TA-7-other.md", "changes/unreleased/TA-7-renamed.md")
        self.write("src/app.py", "print(2)\n")
        self.commit()
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertIn("no fragment", out)

    def test_fragment_in_a_subfolder_is_rejected(self) -> None:
        self.write("src/app.py", "print(2)\n")
        self.write("changes/unreleased/sub/TA-9-x.md", "junk\n")
        self.commit()
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertIn("sub/", out)

    def test_stray_file_next_to_fragments_is_rejected(self) -> None:
        self.write("docs/a.md", "b\n")
        self.write("changes/unreleased/notes.txt", "x\n")
        self.commit()
        self.assertEqual(self.check()[0], 1)

    def test_legal_text_change_needs_a_fragment(self) -> None:
        self.write("docs/legal/terms-of-service.en.md", "new terms\n")
        self.commit()
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertIn("docs/legal/terms-of-service.en.md", out)

    def test_branch_that_merged_main_is_compared_to_the_merge_base(self) -> None:
        # main moves on with code and its own fragment; the docs-only branch merges it.
        self.git("switch", "-q", "main")
        self.write("src/other.py", "print(9)\n")
        self.write("changes/unreleased/TA-8-other.md", fragment(ids="TA-8"))
        self.commit()
        self.git("switch", "-q", "feature/x")
        self.write("docs/a.md", "b\n")
        self.commit()
        self.git("merge", "-q", "--no-edit", "main")
        rc, out = self.check()
        self.assertEqual(rc, 0, out)
        self.assertIn("no code paths changed", out)

    def test_merge_commit_of_the_pull_request_against_its_first_parent(self) -> None:
        # What CI does: --base HEAD^1 --head HEAD on the checked-out merge commit of the PR.
        self.write("src/app.py", "print(2)\n")
        self.commit()
        self.git("switch", "-q", "main")
        self.write("src/other.py", "print(9)\n")
        self.commit()
        self.git("switch", "-q", "--detach", "main")
        self.git("merge", "-q", "--no-ff", "--no-edit", "feature/x")
        self.assertEqual(self.run_tool("check", "--base", "HEAD^1", "--head", "HEAD")[0], 1)
        self.git("switch", "-q", "feature/x")
        self.write("changes/unreleased/TA-1-x.md", fragment())
        self.commit()
        self.git("switch", "-q", "--detach", "main")
        self.git("reset", "-q", "--hard", "main")
        self.git("merge", "-q", "--no-ff", "--no-edit", "feature/x")
        self.assertEqual(self.run_tool("check", "--base", "HEAD^1", "--head", "HEAD")[0], 0)

    def test_unknown_base_is_an_error(self) -> None:
        rc, _ = self.run_tool("check", "--base", "does-not-exist")
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
