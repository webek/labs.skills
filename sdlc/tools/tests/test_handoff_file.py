"""handoff.json with several writers at the same time: no lost note, one session per saved next step."""
from __future__ import annotations

import contextlib
import ctypes
import io
import json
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
                    mock.patch.object(presence.time, "sleep") as sleep:
                self.assertEqual(handoff.load_meta(), expected)
            self.assertEqual(sleep.call_count, waits)

    def test_a_failed_read_is_never_saved_back(self) -> None:
        active = self.folder / "active.json"
        old = {"sessions": [{"session": "s1", "heartbeat": "2026-12-01T10:00:00+00:00"}], "preferred": "codex"}
        active.write_text(json.dumps(old), encoding="utf-8")
        handoff.save_meta({"ts": "2026-12-24T10:00:00+00:00", "from": "codex"})
        handoff.note("kept", "next")
        files = {path: path.read_bytes() for path in (handoff.META, active)}
        busy = [PermissionError(13, "in use")] * 4
        with mock.patch.multiple(presence, ACTIVE=active, LOCK=self.folder / "active.json.lock"), \
                mock.patch.object(presence.time, "sleep"), mock.patch("events.emit_event") as emit, \
                mock.patch.object(handoff, "render", return_value="text"), \
                contextlib.redirect_stderr(io.StringIO()):
            for action, reads in ((lambda: handoff.note("new"), busy), (lambda: handoff.taken("codex"), busy),
                                  (handoff.deliver_notes, busy), (lambda: presence.claim("codex", "s2"), busy),
                                  (lambda: presence.heartbeat("s1"), [json.dumps(old), *busy]),
                                  (lambda: presence.release("s1"), busy),
                                  (lambda: presence.set_preferred(None), busy)):
                with mock.patch.object(Path, "read_text", side_effect=reads), self.assertRaises(PermissionError):
                    action()
            with mock.patch.object(Path, "read_text", side_effect=busy):
                self.assertFalse(handoff.take_finished())  # the Stop hook must not fail
            with mock.patch.object(Path, "read_text", side_effect=busy * 2):
                handoff.write("claude-code", "usage limit")  # autopilot goes on
            self.assertIn("handoff.json was not updated", emit.call_args[1]["note"])
            for tool, *args in ((handoff, "note", "new"), (presence, "use", "codex")):
                with mock.patch.object(Path, "read_text", side_effect=busy), \
                        mock.patch.object(sys, "argv", ["tool", *args]), self.assertRaises(SystemExit) as stop:
                    tool.main()
                self.assertRegex(str(stop.exception.code), r"^error: .*; run the command again$")
        self.assertEqual({path: path.read_bytes() for path in files}, files)

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to read a file that another program holds")
    def test_a_file_held_by_another_program_keeps_its_content(self) -> None:
        handoff.save_meta({"from": "codex"})
        kernel, real = ctypes.WinDLL("kernel32"), presence.write_json
        kernel.CreateFileW.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel.CreateFileW(str(handoff.META), 0x80000000, 0, None, 3, 0, None))  # exclusive

        def write_when_free(path: Path, data: dict) -> bool:  # the other program is done before the write
            kernel.CloseHandle(handle)
            return real(path, data)
        with mock.patch.object(presence, "write_json", write_when_free), self.assertRaises(PermissionError):
            handoff.note("new")
        kernel.CloseHandle(handle)
        self.assertEqual(handoff.load_meta(), {"from": "codex"})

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
