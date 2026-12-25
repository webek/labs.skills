#!/usr/bin/env python3
"""Hand the factory over between agent harnesses (Claude Code, Codex, Copilot) (stdlib only).

  handoff.py write --from claude [--reason "usage limit until 15:40"] [--last-message-file F]
                                            write .sdlc/handoff.md for whoever continues
  handoff.py note "TEXT"                    add a note for the next session (decisions in flight, long-running work)
  handoff.py next "TEXT"                    the work item of this session is finished; TEXT is the next step. The Stop
                                            hook then lets one session end. Refused in a runner session
  handoff.py show                           print the current handoff
  handoff.py resume [--by codex]            first step of every start or resume: print the handoff and, when
                                            nobody took it yet, mark it taken by this harness (detected)
  handoff.py taken [--by codex]             the next harness read it and continues (default: detected harness)

Everything durable is already in the repository (state.json, Backlog tasks, docs, branches); the handoff
adds what only the stopped session knew: its last message, work in progress, uncommitted worktrees, notes.
autopilot.py writes it when it switches harness; the Claude Code StopFailure hook writes it when a usage
limit stops an interactive session. The orchestrator reads it in Orient (sdlc-factory, step 1); `handoff.py resume` marks
an open handoff taken, and so does Claude Code resuming after its own limit. A bare session start does not.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import presence  # noqa: E402
from paths import SDLC_DIR, STATE_ROOT  # noqa: E402

HANDOFF = SDLC_DIR / "handoff.md"
META = SDLC_DIR / "usage" / "handoff.json"
LOCK = SDLC_DIR / "usage" / "handoff.json.lock"
MAX_MESSAGE = 4000
MAX_NOTES = 10


def platform_name(name: str | None = None) -> str:
    """Canonical harness name (claude -> claude-code, openai-codex -> codex); the current harness when not given;
    "unknown" for a name that is not a harness."""
    import events  # noqa: PLC0415
    return events.known_harness(name) if name else events.detect_platform()


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def git(*args: str, cwd: Path = STATE_ROOT) -> str:
    try:
        p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return p.stdout if p.returncode == 0 else ""


def load_meta(*, to_change: bool = False) -> dict:
    """to_change: the caller saves the data again, so a failed read raises OSError."""
    try:
        data = presence.read_json(META)
    except OSError:
        if to_change:
            raise
        return {}
    if "notes" in data:  # a person may have edited the file: every note has a text and a time, maybe an empty one
        notes = data["notes"] if isinstance(data["notes"], list) else []
        data["notes"] = [{**n, "ts": str(n.get("ts") or ""), "text": str(n["text"])}
                         for n in notes if isinstance(n, dict) and n.get("text")]
    return data


def save_meta(data: dict) -> None:
    """The caller read the data under FileLock(LOCK) and still holds it."""
    presence.write_json(META, data)


def worktrees() -> list[dict]:
    """Linked worktrees (parallel developers) with their branch and uncommitted files."""
    out, current = [], {}
    for line in git("worktree", "list", "--porcelain").splitlines() + [""]:
        if not line:
            if current.get("path"):
                out.append(current)
            current = {}
        elif line.startswith("worktree "):
            current["path"] = line[9:]
        elif line.startswith("branch "):
            current["branch"] = line[7:].removeprefix("refs/heads/")
    for w in out:
        status = git("status", "--porcelain", cwd=Path(w["path"])) if Path(w["path"]).is_dir() else ""
        w["dirty"] = [line[3:] for line in status.splitlines()][:20]
        w["ahead"] = git("rev-list", "--count", "@{upstream}..HEAD", cwd=Path(w["path"])).strip() \
            if Path(w["path"]).is_dir() else ""
    return out


def tasks_in_progress() -> list[dict]:
    try:
        from backlog_setup import read_tasks  # noqa: PLC0415
        from paths import TREE  # noqa: PLC0415
        return [t for t in read_tasks(TREE) if t["status"] in ("In Progress", "In Review")]
    except Exception:  # noqa: BLE001 - a handoff must be written even without a task board
        return []


def recent_events(n: int = 12) -> list[dict]:
    try:
        import events  # noqa: PLC0415
        return events.read_events()[-n:]
    except Exception:  # noqa: BLE001
        return []


def pending_answers() -> list[dict]:
    try:
        import questions  # noqa: PLC0415
        return questions.pending(STATE_ROOT)
    except Exception:  # noqa: BLE001
        return []


def state_summary() -> str:
    try:
        state = json.loads((SDLC_DIR / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "no project state yet (intake)"
    gates = ", ".join(f"{g} {v.get('status')}" for g, v in state.get("gates", {}).items())
    blockers = len(state.get("blockers", []))
    return f"phase `{state.get('phase', '?')}` · gates: {gates or '—'} · blockers: {blockers}"


def render(source: str, reason: str, message: str, meta: dict) -> str:
    lines = [f"# Handoff — {now()}", "",
             f"- From: {source}" + (f" (session {meta.get('session')})" if meta.get("session") else ""),
             f"- Reason: {reason or 'round finished'}", f"- Project: {state_summary()}",
             f"- Branch: `{git('branch', '--show-current').strip() or '?'}` in the main checkout", "",
             "Read this first, then follow the `sdlc-factory` skill from **Orient**. Repository state (state.json, "
             "Backlog, docs, branches, PRs) is the source of truth; this file only adds what the previous session "
             "knew. When you have read it: `python sdlc/tools/handoff.py resume` (marks it taken by your harness).", ""]
    notes = meta.get("notes") or []
    if notes:
        lines += ["## Notes from the previous agent", ""] + [note_line(n) for n in notes] + [""]
    if message.strip():
        text = message.strip()
        if len(text) > MAX_MESSAGE:
            text = "…" + text[-MAX_MESSAGE:]
        lines += ["## Last message of the previous session", "", "```text", text.replace("```", "ʼʼʼ"), "```", ""]
    tasks = tasks_in_progress()
    lines += ["## Tasks in progress", ""]
    lines += [f"- {t['id']} — {t['title']} ({t['status']}" + (f", {', '.join(t['assignees'])}" if t.get("assignees")
                                                              else "") + ")" for t in tasks] or ["- none"]
    lines += ["", "## Worktrees and uncommitted work", ""]
    for w in worktrees():
        dirty = f"{len(w['dirty'])} uncommitted file(s): {', '.join(w['dirty'][:8])}" if w["dirty"] else "clean"
        ahead = f", {w['ahead']} commit(s) not pushed" if w.get("ahead") not in ("", "0") else ""
        lines.append(f"- `{w['path']}` on `{w.get('branch', 'detached')}` — {dirty}{ahead}")
    lines += ["", "Continue unfinished items in their existing worktree and branch; do not start them again.", ""]
    answers = pending_answers()
    if answers:
        lines += ["## Answers handed over by people, not applied yet", ""]
        lines += [f"- {a['id']}: {a['answer'][:200]}" for a in answers] + [""]
    events_ = recent_events()
    if events_:
        lines += ["## Recent activity", ""]
        lines += [f"- {e.get('ts', '')[:16]} {e.get('type')} {e.get('role', '')} {e.get('task', '')} "
                  f"{', '.join(e.get('ids', []))} {e.get('note', '')[:120]}".rstrip() for e in events_] + [""]
    return "\n".join(lines)


@presence.retry_when_changed
def save_handoff(fields: dict, delivered: set) -> None:
    """A note saved while handoff.md was written is not in `delivered`: it waits for `resume`."""
    with presence.FileLock(LOCK):
        meta = load_meta(to_change=True)
        meta.update(fields)
        meta["notes"] = [n for n in meta.get("notes") or [] if (n["ts"], n["text"]) not in delivered]
        save_meta(meta)


def write(source: str, reason: str = "", message: str = "", session: str = "") -> Path:
    import events  # noqa: PLC0415
    source = events.normalize_platform(source)  # kept as given: harnesses.json may name another harness
    fields = {"ts": now(), "from": source, "reason": reason, "session": session, "taken_by": None, "taken_at": None}
    meta = {**load_meta(), **fields}
    HANDOFF.parent.mkdir(parents=True, exist_ok=True)
    HANDOFF.write_text(render(source, reason, message, meta), encoding="utf-8", newline="\n")
    delivered = {(n["ts"], n["text"]) for n in meta.get("notes") or []}
    logged = (reason or "round finished")[:200]
    try:
        save_handoff(fields, delivered)
    except OSError as e:  # the handoff file is what counts: autopilot must go on
        print(f"warning: {e}", file=sys.stderr)
        logged += f" (warning: {META.name} was not updated, so this handoff may not show as waiting)"
    try:  # the dashboard builds its harness timeline (and the reason of each switch) from the activity log
        import events  # noqa: PLC0415
        events.emit_event("handoff.written", platform=source, session=(session or "")[:12], note=logged)
    except Exception:  # noqa: BLE001 - the handoff file is what counts
        pass
    return HANDOFF


@presence.retry_when_changed
def note(text: str, kind: str = "note") -> None:
    with presence.FileLock(LOCK):
        meta = load_meta(to_change=True)
        meta.setdefault("notes", []).append({"ts": now(), "kind": kind, "text": " ".join(text.split())[:500]})
        meta["notes"] = meta["notes"][-MAX_NOTES:]
        save_meta(meta)


@presence.retry_when_changed
def spend_step() -> bool:
    with presence.FileLock(LOCK):
        meta = load_meta(to_change=True)
        fresh = [n for n in meta.get("notes") or []
                 if n.get("kind") == "next" and not n.get("seen") and not n.get("used")]
        for n in fresh:
            n["used"] = True
        if fresh:
            save_meta(meta)
    return bool(fresh)


def take_finished() -> bool:
    """True once after `handoff.py next`: it lets one session end. The note itself stays for the next session.
    False when the file cannot be read or saved: nothing is spent, and the Stop hook decides as without a step."""
    try:
        return spend_step()
    except OSError:
        return False


@presence.retry_when_changed
def deliver_notes() -> list[dict]:
    """Notes saved since the last handoff file, for `resume`. A note is delivered twice, so a session that dies
    right after its start loses nothing."""
    with presence.FileLock(LOCK):
        meta = load_meta(to_change=True)
        notes = meta.get("notes") or []
        if notes:
            meta["notes"] = [{**n, "seen": True} for n in notes if not n.get("seen")]
            save_meta(meta)
    return notes


def note_line(n: dict) -> str:
    return (f"- {n['ts'][:16]} · " + ("next step: " if n.get("kind") == "next" else "") + n["text"]
            + (" (an earlier session has read this)" if n.get("seen") else ""))


@presence.retry_when_changed
def taken(by: str) -> dict:
    with presence.FileLock(LOCK):
        meta = load_meta(to_change=True)
        meta.update({"taken_by": platform_name(by), "taken_at": now()})
        save_meta(meta)
    return meta


def is_open() -> bool:
    meta = load_meta()
    return bool(meta.get("ts")) and not meta.get("taken_by")


def take_if_open(by: str) -> bool:
    """Mark the handoff taken by a harness when a handoff waits; an unknown caller leaves it open."""
    by = platform_name(by)
    if by in ("", "unknown") or not is_open():
        return False
    taken(by)
    log_takeover(by)
    return True


def log_takeover(by: str) -> bool:
    """Log `harness.switch` when another harness takes the handoff over. Nothing is logged when the harness that
    wrote it continues (usage resume, next autopilot round), or when this takeover was just logged (autopilot
    logs it itself when it switches harness)."""
    if by == platform_name(load_meta().get("from")):
        return False
    try:
        import events  # noqa: PLC0415
        since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=10)).replace(microsecond=0).isoformat()
        if any(e.get("platform") == by for e in events.read_events(since, "harness.switch")):
            return False
        events.emit_event("harness.switch", note=f"handoff taken by {by}", platform=by)
    except Exception:  # noqa: BLE001 - the handoff state is what counts
        return False
    return True


def claim_presence(by: str) -> None:
    """The harness that resumes or takes the factory marks itself as working (.sdlc/active.json)."""
    by = platform_name(by)
    if by in ("", "unknown"):
        return
    try:
        import presence  # noqa: PLC0415
        presence.claim(by, presence.session_id(by), source="handoff")
    except Exception:  # noqa: BLE001 - the handoff state is what counts
        pass


def status() -> dict:
    meta = load_meta()
    return {k: meta.get(k) for k in ("ts", "from", "reason", "session", "taken_by", "taken_at")} | {
        "notes": len(meta.get("notes") or []), "file": HANDOFF.relative_to(STATE_ROOT).as_posix()
        if HANDOFF.exists() else None}


def cmd_write(a: argparse.Namespace) -> None:
    try:
        message = Path(a.last_message_file).read_text(encoding="utf-8", errors="replace") if a.last_message_file else ""
    except OSError as e:  # the file of the caller, not one of ours: another try does not help
        sys.exit(f"error: {e}")
    path = write(a.source, a.reason, message, a.session or "")
    print(f"handoff written: {path.relative_to(STATE_ROOT).as_posix()}")


def some_text(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("the text is empty")
    return value


def cmd_note(a: argparse.Namespace) -> None:
    if a.cmd == "next" and os.environ.get("SDLC_RUNNER_TASK"):
        sys.exit("error: a runner session ends by itself; put the next step in the notes of its final JSON line")
    note(a.text, a.cmd)
    print("next step saved; this session may end" if a.cmd == "next" else "note saved for the next session")


def cmd_show(_: argparse.Namespace) -> None:
    print(HANDOFF.read_text(encoding="utf-8") if HANDOFF.exists() else "no handoff yet")


def cmd_taken(a: argparse.Namespace) -> None:
    by = platform_name(a.by)
    if by == "unknown":
        sys.exit("error: this harness is not recognised; pass --by claude-code|codex|copilot")
    changed = load_meta().get("taken_by") != by
    taken(by)
    claim_presence(by)
    print(f"handoff taken by {by}")
    if changed:  # a repeated call by the same harness is not a new switch
        log_takeover(by)


def cmd_resume(a: argparse.Namespace) -> None:
    by = platform_name(a.by)
    print(HANDOFF.read_text(encoding="utf-8") if HANDOFF.exists() else "no handoff yet")
    notes = deliver_notes()
    if notes:
        print("\n".join(["", "## Notes saved after this handoff", ""] + [note_line(n) for n in notes]))
    claim_presence(by)
    if take_if_open(by):
        print(f"\n[handoff marked taken by {by}]")
    elif by == "unknown":
        print("\n[this harness is not recognised: run `handoff.py taken --by <your platform>` yourself]")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("write")
    sp.add_argument("--from", dest="source", required=True)
    sp.add_argument("--reason", default="")
    sp.add_argument("--session")
    sp.add_argument("--last-message-file")
    sp.set_defaults(fn=cmd_write)
    for name in ("note", "next"):
        sp = sub.add_parser(name)
        sp.add_argument("text", type=some_text)
        sp.set_defaults(fn=cmd_note)
    sub.add_parser("show").set_defaults(fn=cmd_show)
    sp = sub.add_parser("taken")
    sp.add_argument("--by", help="harness name (default: detected from the environment)")
    sp.set_defaults(fn=cmd_taken)
    sp = sub.add_parser("resume")
    sp.add_argument("--by", help="harness name (default: detected from the environment)")
    sp.set_defaults(fn=cmd_resume)
    args = p.parse_args()
    try:
        args.fn(args)
    except OSError as e:
        sys.exit(presence.failure(e))


if __name__ == "__main__":
    main()
