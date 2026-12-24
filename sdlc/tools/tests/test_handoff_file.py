"""handoff.json with several writers at the same time: no lost note, one session per saved next step."""
from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import handoff  # noqa: E402
import presence  # noqa: E402


class HandoffFileTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for name, value in {"META": self.folder / "handoff.json", "LOCK": self.folder / "handoff.json.lock",
                            "HANDOFF": self.folder / "handoff.md"}.items():
            patcher = mock.patch.object(handoff, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def at_once(self, action, count: int = 8) -> list:
        """Results of `count` threads that start the action at the same moment."""
        barrier, results = threading.Barrier(count), []

        def work(i: int) -> None:
            barrier.wait()
            results.append(action(i))
        threads = [threading.Thread(target=work, args=(i,)) for i in range(count)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return results

    def test_one_next_step_ends_one_of_the_sessions_that_stop_at_once(self) -> None:
        for _ in range(5):
            handoff.note("dispatch TASK-002", "next")
            self.assertEqual(sorted(self.at_once(lambda i: handoff.take_finished())), [False] * 7 + [True])

    def test_notes_saved_at_once_are_all_kept(self) -> None:
        handoff.save_meta({"ts": "2026-12-23T10:00:00+00:00", "taken_by": "codex"})
        self.at_once(lambda i: handoff.note(f"note {i}"))
        meta = handoff.load_meta()
        self.assertEqual(sorted(n["text"] for n in meta["notes"]), [f"note {i}" for i in range(8)])
        self.assertEqual(meta["taken_by"], "codex")
        self.assertEqual([p.name for p in self.folder.iterdir()], ["handoff.json"])  # no lock, no *.tmp left

    def test_a_note_saved_while_the_handoff_is_written_is_kept(self) -> None:
        handoff.note("early")

        def render(source: str, reason: str, message: str, meta: dict) -> str:
            handoff.note("late")
            return "\n".join(n["text"] for n in meta["notes"])
        with mock.patch.object(handoff, "render", render), mock.patch("events.emit_event"):
            handoff.write("claude-code", "round finished")
        self.assertEqual(handoff.HANDOFF.read_text(encoding="utf-8"), "early")
        self.assertEqual([n["text"] for n in handoff.load_meta()["notes"]], ["late"])

    def test_a_failed_write_is_reported_and_keeps_the_old_file(self) -> None:
        handoff.note("kept")
        with mock.patch.object(presence.os, "replace", side_effect=PermissionError(13, "in use")), \
                mock.patch.object(presence.time, "sleep"), self.assertRaises(OSError):
            handoff.note("lost", "next")
        self.assertEqual([n["text"] for n in handoff.load_meta()["notes"]], ["kept"])
        self.assertEqual([p.name for p in self.folder.iterdir()], ["handoff.json"])

    def test_the_handoff_is_written_while_another_program_holds_the_notes(self) -> None:
        handoff.note("kept")
        with mock.patch.object(presence.os, "replace", side_effect=PermissionError(13, "in use")), \
                mock.patch.object(presence.time, "sleep"), mock.patch("events.emit_event") as emit, \
                mock.patch.object(handoff, "render", return_value="text"), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(handoff.write("claude-code", "usage limit"), handoff.HANDOFF)  # autopilot goes on
        self.assertIn("could not be replaced", err.getvalue())
        self.assertRegex(emit.call_args[1]["note"], r"^usage limit \(warning: handoff\.json was not updated")
        self.assertEqual([n["text"] for n in handoff.load_meta()["notes"]], ["kept"])

    def test_a_read_during_a_replace_is_tried_again(self) -> None:
        handoff.save_meta({"from": "codex"})
        busy, missing = PermissionError(13, "in use"), FileNotFoundError(2, "missing")
        for failures, expected, waits in (([busy] * 3, {"from": "codex"}, 3), ([busy] * 4, {}, 3),
                                          ([missing], {}, 0), (["no JSON"], {}, 0)):
            answers = [*failures, '{"from": "codex"}']
            with mock.patch.object(Path, "read_text", side_effect=answers), \
                    mock.patch.object(handoff.time, "sleep") as sleep:
                self.assertEqual(handoff.load_meta(), expected)
            self.assertEqual(sleep.call_count, waits)

    def test_the_lock_waits_while_windows_deletes_the_file(self) -> None:
        real, answers = os.open, []

        def busy_once(*args: object, **kwargs: object) -> int:
            if answers:
                raise answers.pop()
            return real(*args, **kwargs)
        for name, held in (("nt", True), ("posix", False)):
            answers[:] = [PermissionError(13, "delete pending")]
            lock = presence.FileLock(self.folder / "x.lock")
            with mock.patch.object(presence.os, "open", busy_once), mock.patch.object(presence.os, "name", name):
                lock.__enter__()
            self.assertEqual(lock.held, held, name)
            lock.__exit__()


if __name__ == "__main__":
    unittest.main()
