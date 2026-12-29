#!/usr/bin/env python3
"""Who works on the factory now: harness sessions that checked in, and the preferred harness (stdlib only).

  presence.py show [--json]                          active sessions (heartbeat within 5 minutes) and the preference
  presence.py use codex | use --clear                prefer a harness (autopilot and the runner pick it first)
  presence.py claim --by <harness> [--session S] [--role R] [--task T]
  presence.py release --session S

State: .sdlc/active.json in the main checkout (also from worktrees):
  {"sessions": [{"harness", "session", "role", "task", "pid", "host", "since", "heartbeat", "source"}],
   "preferred": null | "claude-code" | "codex" | "copilot", "updated": ISO time}
The hooks of every harness claim a session on SessionStart, keep it alive with each later hook event, and
release it on SessionEnd; `handoff.py resume`/`taken` claim it too. Writes are atomic (temporary file and
os.replace) under a short lock file, so concurrent hooks do not lose each other's sessions.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import functools
import json
import os
import socket
import sys
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import events  # noqa: E402
from paths import SDLC_DIR  # noqa: E402

ACTIVE = SDLC_DIR / "active.json"
LOCK = SDLC_DIR / "active.json.lock"
STALE_SECONDS = 300
HEARTBEAT_EVERY = 30
FORGET_AFTER = dt.timedelta(days=1)
LOCK_WAIT = 4.0  # longer than LOCK_STALE: whoever meets the lock of a dead process gets it, also in a queue
LOCK_STALE = 3.0  # a holder needs about 0.6 s at most, unless its process is suspended
SESSION_ENV = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "COPILOT_AGENT_SESSION_ID")


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def _parse(ts: object) -> dt.datetime | None:
    try:
        value = dt.datetime.fromisoformat(str(ts))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def harness_name(name: object) -> str:
    return events.normalize_platform(name)


def session_id(harness: str | None = None) -> str:
    """The session of the current process from the harness environment, else `<harness>-<parent pid>`."""
    for var in SESSION_ENV:
        if os.environ.get(var):
            return os.environ[var][:12]
    return f"{harness_name(harness) or events.detect_platform()}-{os.getppid()}"


class ChangedMeanwhile(OSError):
    """Another process saved the file after this one had read it. Nothing was overwritten."""


class FileData(dict):
    """The object in a JSON file; `text` is the file as it was read (None: no file), for the check in write_json()."""

    def __init__(self, data: object, text: str | None) -> None:
        super().__init__(data if isinstance(data, dict) else {})
        self.text = text


def file_text(path: Path) -> str | None:
    try:  # an editor may have put a byte order mark first, or saved the file in another encoding
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except FileNotFoundError:
        return None


def read_json(path: Path) -> FileData:
    """The object in a JSON file; {} when the file is missing or no JSON. OSError when it cannot be read: on Windows
    another program can hold it, and a caller that saves the data again must not take that for an empty file.
    Change and save this object itself: a copy is saved without the check in write_json()."""
    text = None
    for attempt in range(4):
        try:
            text = file_text(path)
            return FileData(json.loads(text or ""), text)
        except ValueError:
            break
        except PermissionError:  # Windows, also while another process replaces the file
            if attempt == 3:
                raise
            time.sleep(0.02)
    return FileData({}, text)


def load(*, to_change: bool = False) -> dict:
    """to_change: the caller saves the data again, so a failed read raises OSError."""
    try:
        data = read_json(ACTIVE)
    except OSError:
        if to_change:
            raise
        data = {}
    sessions = data.get("sessions")
    data["sessions"] = [s for s in sessions if isinstance(s, dict)] if isinstance(sessions, list) else []
    data.setdefault("preferred", None)
    data.setdefault("updated", None)
    return data


class FileLock:
    """Exclusive lock file; a lock older than LOCK_STALE seconds, or dated that far in the future (the clock was set
    back), belongs to a dead writer and is taken over.
    TimeoutError after LOCK_WAIT without the lock: nobody writes without it, and losing one heartbeat beats blocking a
    hook. The file stays open while the lock is held: Windows then lets nobody remove it, elsewhere owned() notices."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def owned(self) -> bool:
        try:
            return os.fstat(self.fd).st_nlink > 0  # 0: another process has removed the file
        except OSError:  # on a Windows drive in WSL, once a Windows process has taken it over and removed it again;
            return False  # while that process still holds it, the answer is True, and Windows refuses the unlink

    def __enter__(self) -> FileLock:
        deadline = time.monotonic() + LOCK_WAIT
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while time.monotonic() < deadline:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                if os.name != "nt":  # a waiter may be removing this lock, which it takes for the dead one before it
                    time.sleep(0.02)
                if os.name == "nt" or self.owned():
                    return self
                os.close(self.fd)
            except FileExistsError:
                try:
                    if abs(time.time() - self.path.stat().st_mtime) > LOCK_STALE:
                        self.path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                time.sleep(0.02)
            except OSError as e:  # while the holder deletes the lock file: PermissionError on Windows,
                if os.name == "nt":  # FileNotFoundError in WSL when that is a Windows process
                    busy = isinstance(e, PermissionError)
                else:
                    busy = isinstance(e, FileNotFoundError) and self.path.parent.is_dir()
                if not busy:
                    raise
                time.sleep(0.02)
        raise TimeoutError(f"{self.path} is held by another process")

    def __exit__(self, *exc: object) -> None:
        owned = self.owned()
        with contextlib.suppress(OSError):
            os.close(self.fd)  # before the unlink: Windows removes no open file
            if owned:  # else it is the lock of the process that has taken over
                self.path.unlink()


def write_json(path: Path, data: dict) -> None:
    """Replace a JSON file in one step, so a reader never sees half of it (on Windows it can get PermissionError
    meanwhile). OSError when nothing was saved; the old file is then unchanged. ChangedMeanwhile when the content is no
    longer what read_json() read for this data (not the stat: two quick saves can have the same one on Linux)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # unique per process and thread: the runner saves from several threads of one process
    tmp = path.with_name(f"{path.stem}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        for attempt in range(5):
            try:
                if isinstance(data, FileData) and file_text(path) != data.text:
                    raise ChangedMeanwhile(f"{path} was changed by another process at the same moment")
                os.replace(tmp, path)
                return
            except PermissionError as e:  # Windows: a reader holds the file open for a moment
                if attempt == 4:
                    raise PermissionError(f"{path} could not be replaced: {e.strerror}") from None
                time.sleep(0.05 * (attempt + 1))
    finally:
        with contextlib.suppress(OSError):  # already gone after a replace
            tmp.unlink()


def retry_when_changed(change):
    """Decorator for a function that reads, changes, and saves a file: it runs once more after ChangedMeanwhile."""
    @functools.wraps(change)
    def run(*args: object, **kwargs: object) -> object:
        try:
            return change(*args, **kwargs)
        except ChangedMeanwhile:
            return change(*args, **kwargs)
    return run


def failure(e: OSError) -> str:
    """The last line of a command that saved nothing. Another try helps when another process was faster or has the
    lock, and for a file in use. Only Windows answers PermissionError for one; elsewhere it is the mode or the owner."""
    if isinstance(e, (ChangedMeanwhile, TimeoutError)):
        return f"error: {e}; run the command again"
    in_use = os.name == "nt" and isinstance(e, PermissionError)
    return f"error: {e}" + ("; another program holds the file open; run the command again" if in_use else "")


def save(data: dict) -> None:
    now = utcnow()
    data["sessions"] = [s for s in data["sessions"]
                        if (_parse(s.get("heartbeat")) or now) > now - FORGET_AFTER]
    data["updated"] = now.isoformat()
    write_json(ACTIVE, data)


def _emit(event_type: str, **fields: object) -> None:
    try:
        events.emit_event(event_type, **fields)
    except Exception:  # noqa: BLE001 - presence never fails because of the activity log
        pass


@retry_when_changed
def claim(harness: str, session: str, role: str = "orchestrator", task: str | None = None, source: str = "hook",
          pid: int | None = None) -> dict:
    """Mark a session of a harness as working. A known session is refreshed; a new one logs presence.claim, except
    from a hook, whose session.start already is in the log."""
    harness = events.known_harness(harness)
    session = str(session or session_id(harness))[:40]
    now = utcnow().isoformat()
    with FileLock(LOCK):
        data = load(to_change=True)
        entry = next((s for s in data["sessions"] if s.get("session") == session), None)
        new = entry is None
        if new:
            entry = {"harness": harness, "session": session, "role": role, "task": task, "pid": pid or os.getpid(),
                     "host": socket.gethostname(), "since": now, "heartbeat": now, "source": source}
            data["sessions"].append(entry)
        else:
            entry.update({"harness": harness if harness not in ("", "unknown") else entry.get("harness"),
                          "role": role or entry.get("role"), "task": task or entry.get("task"), "heartbeat": now,
                          "source": source})
        save(data)
    if new and source != "hook":
        _emit("presence.claim", platform=harness, session=session[:12], role=role, task=task,
              note=f"{harness} working ({source})")
    return dict(entry)


@retry_when_changed
def heartbeat(session: str, task: str | None = None) -> dict | None:
    """Keep a claimed session alive; writes at most every HEARTBEAT_EVERY seconds unless the task changes.
    None when the session never claimed."""
    session = str(session)[:40]
    now = utcnow()
    current = next((s for s in load()["sessions"] if s.get("session") == session), None)
    if current is None:
        return None
    last = _parse(current.get("heartbeat"))
    if last and (now - last).total_seconds() < HEARTBEAT_EVERY and (task is None or task == current.get("task")):
        return current
    with FileLock(LOCK):
        data = load(to_change=True)
        entry = next((s for s in data["sessions"] if s.get("session") == session), None)
        if entry is None:
            return None
        entry["heartbeat"] = now.isoformat()
        if task:
            entry["task"] = task
        save(data)
    return dict(entry)


@retry_when_changed
def release(session: str) -> bool:
    """Remove a session; True when it was there."""
    session = str(session)[:40]
    with FileLock(LOCK):
        data = load(to_change=True)
        entry = next((s for s in data["sessions"] if s.get("session") == session), None)
        if entry is None:
            return False
        data["sessions"].remove(entry)
        save(data)
    _emit("presence.release", platform=entry.get("harness"), session=session[:12], role=entry.get("role"),
          note=f"{entry.get('harness')} stopped")
    return True


def active(stale_seconds: int = STALE_SECONDS, data: dict | None = None) -> list[dict]:
    """Sessions with a heartbeat within stale_seconds, newest heartbeat first."""
    cutoff = utcnow() - dt.timedelta(seconds=stale_seconds)
    found = [dict(s) for s in (data or load())["sessions"] if (_parse(s.get("heartbeat")) or cutoff) > cutoff]
    return sorted(found, key=lambda s: s.get("heartbeat") or "", reverse=True)


def preferred() -> str | None:
    value = harness_name(load().get("preferred"))
    return value if value in events.HARNESSES else None


@retry_when_changed
def set_preferred(name: str | None) -> str | None:
    """Prefer a harness (or none). Raises ValueError for a name that is not a harness."""
    value = harness_name(name) if name else None
    if value is not None and value not in events.HARNESSES:
        raise ValueError(f"unknown harness {name!r}; use one of {', '.join(events.HARNESSES)}")
    with FileLock(LOCK):
        data = load(to_change=True)
        changed = data.get("preferred") != value
        data["preferred"] = value
        save(data)
    if changed:
        _emit("harness.preferred", harness=value,
              note=f"preferred harness: {value or 'none (harnesses.json order)'}")
    return value


def cmd_show(a: argparse.Namespace) -> None:
    data = load()
    live = active(data=data)
    if a.json:
        print(json.dumps({"sessions": live, "preferred": preferred(), "updated": data.get("updated")},
                         ensure_ascii=False, indent=1))
        return
    print(f"preferred harness: {preferred() or 'none (harnesses.json order)'}")
    if not live:
        print("no harness is working now")
    for s in live:
        task = f" on {s['task']}" if s.get("task") else ""
        print(f"{s.get('harness', '?'):<12} {s.get('role') or '-':<14} session {s.get('session')}{task} "
              f"since {str(s.get('since', ''))[:16]} heartbeat {str(s.get('heartbeat', ''))[11:19]} ({s.get('source')})")


def cmd_use(a: argparse.Namespace) -> None:
    if a.clear == bool(a.harness):
        sys.exit("error: give a harness (claude-code, codex, copilot) or --clear")
    try:
        value = set_preferred(None if a.clear else a.harness)
    except ValueError as e:
        sys.exit(f"error: {e}")
    print(f"preferred harness: {value or 'none (harnesses.json order)'}")


def cmd_claim(a: argparse.Namespace) -> None:
    harness = harness_name(a.by)
    if harness not in events.HARNESSES:
        sys.exit(f"error: unknown harness {a.by!r}; use one of {', '.join(events.HARNESSES)}")
    print(json.dumps(claim(harness, a.session or session_id(harness), a.role, a.task, source="cli"),
                     ensure_ascii=False))


def cmd_release(a: argparse.Namespace) -> None:
    print("released" if release(a.session) else "no such session")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("show")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_show)
    sp = sub.add_parser("use")
    sp.add_argument("harness", nargs="?")
    sp.add_argument("--clear", action="store_true")
    sp.set_defaults(fn=cmd_use)
    sp = sub.add_parser("claim")
    sp.add_argument("--by", required=True)
    sp.add_argument("--session")
    sp.add_argument("--role", default="orchestrator")
    sp.add_argument("--task")
    sp.set_defaults(fn=cmd_claim)
    sp = sub.add_parser("release")
    sp.add_argument("--session", required=True)
    sp.set_defaults(fn=cmd_release)
    args = p.parse_args()
    try:
        args.fn(args)
    except OSError as e:
        sys.exit(failure(e))


if __name__ == "__main__":
    main()
