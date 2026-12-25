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
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import events  # noqa: E402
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
                with mock.patch.object(Path, "read_text", side_effect=busy):
                    self.assertRegex(self.failed(tool, *args), r"^error: .*; run the command again$")
        self.assertEqual({path: path.read_bytes() for path in files}, files)

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to read a file that another program holds")
    def test_a_file_held_by_another_program_keeps_its_content(self) -> None:
        handoff.save_meta({"from": "codex"})
        kernel, real = ctypes.WinDLL("kernel32"), presence.write_json
        kernel.CreateFileW.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel.CreateFileW(str(handoff.META), 0x80000000, 0, None, 3, 0, None))  # exclusive

        self.assertNotEqual(handle.value, ctypes.c_void_p(-1).value, "CreateFileW failed")

        def write_when_free(path: Path, data: dict) -> None:  # the other program is done before the write
            kernel.CloseHandle(handle)
            real(path, data)
        with mock.patch.object(presence, "write_json", write_when_free), self.assertRaises(PermissionError):
            handoff.note("new")
        kernel.CloseHandle(handle)
        self.assertEqual(handoff.load_meta(), {"from": "codex"})

    def failed(self, tool, *args: str) -> str:
        """The error of a command that must fail, as on Windows."""
        with mock.patch.object(sys, "argv", ["tool", *args]), mock.patch.object(presence.os, "name", "nt"), \
                mock.patch.object(handoff, "Path", type(self.folder)), self.assertRaises(SystemExit) as stop:
            tool.main()
        return str(stop.exception.code)

    def test_a_session_or_a_choice_that_was_not_saved_is_an_error(self) -> None:
        active = self.folder / "active.json"
        with mock.patch.multiple(presence, ACTIVE=active, LOCK=self.folder / "active.json.lock"), \
                mock.patch("events.emit_event") as emit:
            presence.set_preferred("copilot")
            presence.claim("codex", "s2")
            before = active.read_bytes(), emit.call_count
            with mock.patch.object(presence.os, "replace", side_effect=PermissionError(13, "in use")), \
                    mock.patch.object(presence.time, "sleep") as sleep:
                for args in (("use", "codex"), ("release", "--session", "s2"),
                             ("claim", "--by", "codex", "--session", "s3")):
                    self.assertRegex(self.failed(presence, *args),
                                     r"^error: .*could not be replaced.*; run the command again$")
                with mock.patch.object(presence.os, "name", "nt"), self.assertRaises(PermissionError):
                    presence.heartbeat("s2", task="TASK-002")
            self.assertEqual(sleep.call_count, 4 * 4)  # no wait after the last try
            self.assertEqual((active.read_bytes(), emit.call_count), before)  # and the activity log says nothing
        self.assertEqual([p.name for p in self.folder.iterdir()], ["active.json"])

    def test_only_a_file_in_use_is_worth_another_try(self) -> None:
        for name, advice in (("nt", "; another program holds the file open; run the command again"), ("posix", "")):
            with mock.patch.object(presence.os, "name", name):
                self.assertEqual(presence.failure(PermissionError(13, "denied")), "error: [Errno 13] denied" + advice)

        def disk_full(path: Path, *_: object, **__: object) -> None:
            path.touch()
            raise OSError(28, "disk full")
        with mock.patch.multiple(presence, ACTIVE=self.folder / "active.json", LOCK=self.folder / "active.json.lock"), \
                mock.patch.object(Path, "write_text", autospec=True, side_effect=disk_full):
            for tool, *args in ((handoff, "note", "new"), (presence, "use", "codex")):
                self.assertEqual(self.failed(tool, *args), "error: [Errno 28] disk full")
        self.assertEqual(list(self.folder.iterdir()), [])  # no *.tmp left
        self.assertRegex(self.failed(handoff, "write", "--from", "claude", "--last-message-file",
                                     str(self.folder / "x")), r"^error: .*No such file[^;]*$")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError(13, "in use")):
            self.assertEqual(self.failed(handoff, "write", "--from", "claude", "--last-message-file", "x"),
                             "error: [Errno 13] in use")

    def test_a_file_edited_by_a_person_is_still_read(self) -> None:
        notes = [{"text": "no time"}, {"ts": "2026-12-24T10:00:00+00:00"}, "no note", {"ts": None, "text": 7}]
        for encoding in ("utf-8", "utf-8-sig"):
            handoff.META.write_text(json.dumps({"from": "codex", "notes": notes}), encoding=encoding)
            self.assertEqual([handoff.note_line(n) for n in handoff.deliver_notes()], ["-  · no time", "-  · 7"])
            handoff.note("new")
            self.assertEqual(handoff.load_meta()["from"], "codex", encoding)
            with mock.patch.object(handoff, "render", return_value="text"), mock.patch("events.emit_event"):
                handoff.write("claude-code")  # autopilot calls it without a guard
            self.assertEqual(handoff.load_meta()["notes"], [])
        handoff.META.write_text('{"notes": 5}', encoding="utf-8")
        self.assertEqual(handoff.load_meta(), {"notes": []})

    def test_a_lock_that_was_left_behind_is_taken_over(self) -> None:
        path = self.folder / "x.lock"
        for age, held in ((1, False), (4, True), (-1, False), (-60, True)):  # negative: the clock was set back
            path.touch()
            os.utime(path, (time.time() - age,) * 2)
            with mock.patch.object(presence, "LOCK_WAIT", 0.3), \
                    contextlib.nullcontext() if held else self.assertRaises(TimeoutError), presence.FileLock(path):
                self.assertTrue(held, age)

    def test_a_change_of_another_process_is_never_overwritten(self) -> None:
        active, real, error = self.folder / "active.json", presence.write_json, presence.ChangedMeanwhile
        meta = json.dumps({"notes": [{"ts": "2026-12-24T10:00:00+00:00", "kind": "next", "text": "step"}]})
        state = json.dumps({"sessions": [{"session": "s1", "heartbeat": presence.utcnow().isoformat()}]})

        def meanwhile(times: int):
            """write_json(), but another process saves the file just before it, `times` times."""
            left = [None] * times

            def write_json(path: Path, data: dict) -> None:
                if left:
                    left.pop()
                    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
                    path.write_text(json.dumps({**old, "other": old.get("other", 0) + 1}), encoding="utf-8")
                real(path, data)
            return mock.patch.object(presence, "write_json", write_json)
        with mock.patch.multiple(presence, ACTIVE=active, LOCK=self.folder / "active.json.lock"), \
                mock.patch("events.emit_event"), mock.patch.object(handoff, "render", return_value="text"), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            for path, before, action, failed, done in (  # failed: the result after two changes in a row
                    (handoff.META, None, lambda: handoff.note("new"), error, lambda d: d["notes"][0]["text"] == "new"),
                    (handoff.META, meta, lambda: handoff.note("new"), error, lambda d: len(d["notes"]) == 2),
                    (handoff.META, meta, lambda: handoff.taken("codex"), error, lambda d: d.get("taken_by") == "codex"),
                    (handoff.META, meta, handoff.deliver_notes, error, lambda d: d["notes"][0].get("seen")),
                    (handoff.META, meta, handoff.take_finished, False, lambda d: d["notes"][0].get("used")),
                    (handoff.META, meta, lambda: handoff.write("codex"), handoff.HANDOFF, lambda d: d.get("from")),
                    (active, None, lambda: presence.claim("codex", "s2"), error, lambda d: d["sessions"]),
                    (active, state, lambda: presence.heartbeat("s1", "T"), error, lambda d: d["sessions"][0]["task"]),
                    (active, state, lambda: presence.release("s1"), error, lambda d: not d["sessions"]),
                    (active, state, lambda: presence.set_preferred("codex"), error, lambda d: d.get("preferred"))):
                for times in (1, 2):
                    path.unlink(missing_ok=True)
                    if before:
                        path.write_text(before, encoding="utf-8")
                    with meanwhile(times):
                        if times == 1:
                            self.assertIsNot(action(), False)
                        elif failed is error:
                            self.assertRaises(error, action)
                        else:
                            self.assertEqual(action(), failed)
                    saved = json.loads(path.read_text(encoding="utf-8"))
                    self.assertEqual(saved.pop("other"), times)
                    self.assertTrue(done(saved) if times == 1 else saved == json.loads(before or "{}"), saved)
            self.assertRegex(err.getvalue(), r"^warning: .*changed by another process")  # of write()
            for tool, *args in ((handoff, "next", "new"), (presence, "use", "codex")):
                with meanwhile(2):
                    self.assertRegex(self.failed(tool, *args), r"^error: .*json was changed .*; run the command again$")
        with mock.patch.object(presence.os, "name", "posix"):
            self.assertEqual(presence.failure(error("x")), "error: x; run the command again")

    def test_a_file_deleted_since_the_read_is_not_written_back(self) -> None:
        handoff.note("old")
        data = handoff.load_meta()
        handoff.META.unlink()
        self.assertRaises(presence.ChangedMeanwhile, presence.write_json, handoff.META, data)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_only_a_change_is_worth_a_second_try(self) -> None:
        for error, tries in ((presence.ChangedMeanwhile, 2), (TimeoutError, 1), (PermissionError, 1)):
            change = mock.Mock(side_effect=error("x"), __name__="change")
            self.assertRaises(error, presence.retry_when_changed(change))
            self.assertEqual(change.call_count, tries, error)

    def test_a_hook_writes_its_event_before_it_checks_in(self) -> None:
        for name, known, expected in (("SessionStart", False, ["session.start", "SessionStart"]),
                                      ("SessionEnd", False, ["session.end", "SessionEnd"]),
                                      ("SubagentStart", False, ["subagent.start", "opened", "SubagentStart"]),
                                      ("SubagentStart", True, ["SubagentStart"]),  # a repeated event
                                      ("SubagentStop", False, ["SubagentStop"]),  # an orphan
                                      ("PreToolUse", False, ["PreToolUse"])):
            done = []
            with mock.patch.multiple(events, emit_event=lambda kind, **_: done.append(kind),
                                     recently_logged=lambda *_: known, agent_closed=lambda _: False,
                                     agent_opened=lambda *_: done.append("opened"),
                                     _presence=lambda hook, _: done.append(hook)):
                events.from_hook({"hook_event_name": name, "session_id": "s1", "agent_id": "a1"})
                events.from_hook({"hook_event_name": "PreToolUse"})  # without a session: no check-in
            self.assertEqual(done, expected)
        with mock.patch.object(events, "emit_event", side_effect=OSError(28, "disk full")), \
                mock.patch.object(events, "recently_logged", return_value=False), \
                mock.patch.object(events, "_presence") as check_in, self.assertRaises(OSError):
            events.from_hook({"hook_event_name": "SessionStart", "session_id": "s1"})
        check_in.assert_called_once_with("SessionStart", "s1")

    def test_a_change_between_two_tries_to_save_is_kept(self) -> None:
        handoff.note("old")
        with mock.patch.object(presence.os, "replace", wraps=os.replace,
                               side_effect=[PermissionError(13, "in use"), mock.DEFAULT]), \
                mock.patch.object(presence.time, "sleep", side_effect=lambda _: handoff.META.write_text('{"by": 1}')):
            handoff.note("new")
        meta = handoff.load_meta()
        self.assertEqual((meta["by"], [n["text"] for n in meta["notes"]]), (1, ["new"]))

    def test_a_file_that_is_no_json_is_replaced(self) -> None:
        for content in (b"", b"no JSON", b"[1]", b"\xff\xfe{\x00"):  # the last one: UTF-16
            handoff.META.write_bytes(content)
            handoff.note("new")
            self.assertEqual([n["text"] for n in handoff.load_meta()["notes"]], ["new"], content)

    def test_nobody_writes_without_the_lock(self) -> None:
        handoff.note("kept", "next")
        with presence.FileLock(handoff.LOCK), mock.patch.object(presence, "LOCK_WAIT", 0.1), \
                mock.patch.object(handoff, "render", return_value="text"), mock.patch("events.emit_event"), \
                contextlib.redirect_stderr(io.StringIO()) as err:  # another process stands still in the lock
            self.assertRegex(self.failed(handoff, "note", "new"), r"^error: .*lock is held .*; run the command again$")
            self.assertFalse(handoff.take_finished())
            handoff.write("codex")  # autopilot goes on
        self.assertRegex(err.getvalue(), r"^warning: .*lock is held by another process")
        self.assertEqual([(n["text"], n.get("used")) for n in handoff.load_meta()["notes"]], [("kept", None)])
        self.assertGreater(presence.LOCK_WAIT, presence.LOCK_STALE)  # else the lock of a dead process is an error
        with mock.patch.object(presence.os, "name", "posix"):
            self.assertEqual(presence.failure(TimeoutError("x")), "error: x; run the command again")

    def test_only_the_owner_removes_a_lock(self) -> None:
        path, opened, real_open, real_close, real_unlink = self.folder / "x.lock", set(), os.open, os.close, os.unlink

        def open_lock(*args: object) -> int:
            fd = real_open(*args)
            opened.add(fd)
            return fd

        def unlink(file: object) -> None:
            if opened:  # on every system as on Windows, where nobody removes an open file
                raise PermissionError(13, "in use")
            real_unlink(file)
        with mock.patch.multiple(presence.os, open=open_lock, unlink=unlink,
                                 close=lambda fd: (opened.discard(fd), real_close(fd))), \
                mock.patch.object(presence.os, "fstat", wraps=os.fstat) as fstat, \
                mock.patch.object(presence.time, "sleep") as sleep, mock.patch.object(presence, "LOCK_WAIT", 0.3):
            with presence.FileLock(path):  # its process stands still
                os.utime(path, (time.time() - 4,) * 2)
                self.assertRaises(TimeoutError, presence.FileLock(path).__enter__)
            self.assertFalse(path.exists() or opened)
            for answer in (mock.Mock(st_nlink=0), FileNotFoundError(2, "as on a Windows drive in WSL")):
                with presence.FileLock(path):
                    fstat.side_effect = [answer]  # another process has taken it over
                fstat.side_effect = None
                self.assertTrue(path.exists() and not opened, answer)
                real_unlink(path)
            with presence.FileLock(path):
                opened.add(-1)  # another process gets it between the close and the unlink: no error
            opened.clear()  # and `path` is a lock that is held
            # during the short wait another waiter removes the new lock: once its holder has removed the old one, and at the
            # first try, without a lock before it
            lost = {"side_effect": lambda fd: mock.Mock(st_nlink=0)}
            for steps in ([lambda: real_unlink(path), lambda: fstat.configure_mock(**lost)],
                          [lambda: fstat.configure_mock(**lost)]):
                fstat.side_effect = None
                sleep.side_effect = lambda _, steps=steps: steps and steps.pop(0)()
                with mock.patch.object(presence.os, "name", "posix"):
                    self.assertRaises(TimeoutError, presence.FileLock(path).__enter__)
                self.assertFalse(steps or opened)
                real_unlink(path)

    def test_the_lock_waits_while_windows_deletes_the_file(self) -> None:
        real, answers = os.open, []

        def busy_once(*args: object, **kwargs: object) -> int:
            if answers:
                raise answers.pop()
            return real(*args, **kwargs)
        for name, error, held in (("nt", PermissionError, True), ("posix", PermissionError, False),
                                  ("nt", FileNotFoundError, False), ("posix", FileNotFoundError, True)):  # WSL
            answers[:] = [error(13, "delete pending")]
            lock = presence.FileLock(self.folder / "x.lock")
            with mock.patch.object(presence.os, "open", busy_once), mock.patch.object(presence.os, "name", name), \
                    mock.patch.object(presence.time, "sleep") as sleep, \
                    contextlib.nullcontext() if held else self.assertRaises(error), lock:
                self.assertTrue(held, name)
            # one wait before the next try; outside Windows one more before the second look at the own lock
            self.assertEqual(sleep.call_count, held + (held and name == "posix"), (name, error))

    def test_a_lock_in_a_missing_folder_fails_at_once(self) -> None:
        lock = presence.FileLock(self.folder / "gone" / "x.lock")
        with mock.patch.object(Path, "mkdir"), mock.patch.object(presence.os, "name", "posix"), \
                mock.patch.object(presence.time, "sleep") as sleep, self.assertRaises(FileNotFoundError):
            lock.__enter__()
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
