#!/usr/bin/env python3
"""Questions for people in one place, with answers handed back to the agents (stdlib only).

  questions.py list [--all] [--json]       open questions (with --all also answered ones)
  questions.py answer ID TEXT [--notes N]  save a draft answer; ID is Q-003 or IQ-1.2 (interview question 1.2)
  questions.py discard ID                  drop a draft answer
  questions.py submit [--by NAME]          hand the drafts to the agents: decision files, interview answers, event
  questions.py pending [--json]            answers handed over that the orchestrator has not applied yet
  questions.py applied ID [ID ...]         the orchestrator applied these answers
  questions.py wait [--timeout SECONDS]    block until answers or a gate/checkpoint decision arrive (exit 0),
                                           or the timeout passes (exit 3). Run it in the background at a stop
                                           with --timeout 7000 (under the 2-hour background limit): exit 0
                                           wakes the session to apply what arrived; on exit 3 start it again.

Sources:
  Q-###    one-way-door decisions in .sdlc/decisions-pending.md (sdlc/standards/decisions.md)
  IQ-n.m   rows of the discovery interview, docs/00-discovery/interview.md, whose Answer column is empty
Drafts and handed-over answers live in .sdlc/answers.json. Handing over writes
  Q-###  -> context/team/<date>-decision-Q-###.md (same file as a chat answer or the dashboard)
  IQ-n.m -> context/client/<date>-interview-answers.md (the discovery skill records them in interview.md)
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import STATE_ROOT  # noqa: E402

Q_HEADING = re.compile(r"^## (?P<id>Q-\d{3})\s*[—:-]*\s*(?P<title>.*)$", re.M)
OPTION = re.compile(r"(?:^|\s)([A-Z])\)\s*")
ATTR = re.compile(r"^\s*[-*]\s+\**(?P<k>[A-Z][A-Za-z ]{1,30})\**\s*:\s*(?P<v>.*)$")
ID = re.compile(r"^(Q-\d{3}|IQ-\d+(?:\.\d+)*)$")
INTERVIEW = Path("docs/00-discovery/interview.md")
STORE = Path(".sdlc/answers.json")


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def author(root: Path) -> str:
    try:
        name = subprocess.run(["git", "config", "user.name"], cwd=root, capture_output=True, text=True,
                              timeout=5, check=False).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        name = ""
    return name or getpass.getuser()


# ---------- store ----------

TEXT_LIMITS = {"answer": 5000, "notes": 10000, "by": 120, "ts": 40, "submitted_at": 40, "submitted_by": 120,
               "file": 200, "applied": 40}


def clean_entry(entry: object) -> dict | None:
    """Keep only known fields as capped strings; anything else in the store is ignored."""
    if not isinstance(entry, dict):
        return None
    out: dict = {"answer": "", "notes": ""}
    for key, cap in TEXT_LIMITS.items():
        if key in entry:
            value = entry[key]
            out[key] = None if value is None and key == "applied" else str(value or "")[:cap]
    return out


def load(root: Path) -> dict:
    """The answer store, keeping only entries whose key is a valid question ID (Q-### or IQ-n.m)."""
    try:
        data = json.loads((root / STORE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    for part in ("drafts", "submitted"):
        raw = data.get(part)
        entries = {k: clean_entry(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
        data[part] = {k: v for k, v in entries.items() if isinstance(k, str) and ID.match(k) and v is not None}
    return data


def save(root: Path, data: dict) -> None:
    path = root / STORE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ---------- sources ----------

def decision_files(root: Path) -> dict[str, str]:
    out = {}
    for path in sorted((root / "context" / "team").glob("*-decision-*.md")):
        m = re.search(r"-decision-(Q-\d{3})", path.name)
        if m:
            out[m[1]] = path.relative_to(root).as_posix()
    return out


def attrs(block: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in block.splitlines():
        m = ATTR.match(line)
        if m and m["k"] not in out:
            out[m["k"]] = m["v"].strip()
    return out


def text_of(path: Path, again: bool = True) -> str:
    """The text of a file; "" without the file. A read that fails is tried once more after 2 s, then raised."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except (OSError, ValueError):  # ValueError: half a character of a file that is being written
        if not again:
            raise
        time.sleep(2)
        return text_of(path, again=False)


def decision_questions(root: Path) -> list[dict]:
    """Q-### blocks of .sdlc/decisions-pending.md with options, recommendation, and status."""
    text = text_of(root / ".sdlc" / "decisions-pending.md")
    answered = decision_files(root)
    matches = list(Q_HEADING.finditer(text))
    out = []
    for i, m in enumerate(matches):
        block = text[m.end():matches[i + 1].start() if i + 1 < len(matches) else len(text)]
        a = attrs(block)
        asked = a.get("Asked", "")
        status = re.search(r"Status:\s*(.*)$", asked)
        state = (status[1] if status else a.get("Status", "open")).strip()
        parts = OPTION.split(a.get("Options", ""))
        options = [{"key": parts[j], "text": parts[j + 1].strip()} for j in range(1, len(parts) - 1, 2)]
        out.append({"id": m["id"], "source": "decision", "title": m["title"].strip(), "group": a.get("Category", ""),
                    "blocks": a.get("Blocks", ""), "options": options, "recommendation": a.get("Recommendation", ""),
                    "default": "", "priority": "", "asked": asked.split("·")[0].strip(),
                    "status": "open" if state.startswith("open") else "answered",
                    "answer_file": answered.get(m["id"]), "file": ".sdlc/decisions-pending.md"})
    return out


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def interview_questions(root: Path) -> list[dict]:
    """Rows `| 1.1 | must | Question | Proposed default | Answer |` of the discovery interview."""
    path = root / INTERVIEW
    if not path.exists():
        return []
    out, group, header = [], "", None
    for line in text_of(path).splitlines():
        if line.startswith("## "):
            group, header = line[3:].strip(), None
            continue
        if not line.lstrip().startswith("|"):
            header = None if not line.strip() else header
            continue
        row = cells(line)
        if header is None:
            header = [c.lower() for c in row]
            continue
        if all(set(c) <= set("-: ") for c in row):
            continue
        get = lambda name, default="": next((row[i] for i, h in enumerate(header)  # noqa: E731
                                             if h.startswith(name) and i < len(row)), default)
        number = get("#") or (row[0] if row else "")
        question = get("question")
        if not re.fullmatch(r"\d+(?:\.\d+)*", number) or not question:
            continue
        answer = get("answer")
        out.append({"id": f"IQ-{number}", "source": "interview", "title": question, "group": group,
                    "blocks": "", "options": [], "recommendation": "", "default": get("proposed"),
                    "priority": get("priority"), "asked": "", "status": "answered" if answer else "open",
                    "answer_file": None, "file": INTERVIEW.as_posix(), "recorded_answer": answer})
    return out


def collect(root: Path = STATE_ROOT, include_answered: bool = False) -> list[dict]:
    data = load(root)
    items = []
    for q in decision_questions(root) + interview_questions(root):
        sub = data["submitted"].get(q["id"])
        if q["status"] == "open" and sub:  # handed over: waits until the orchestrator applies it
            q["status"] = "answered" if sub.get("applied") else "submitted"
        elif q["status"] == "open" and q.get("answer_file"):  # answered in the chat or an older dashboard
            q["status"] = "answered"
        q["draft"] = data["drafts"].get(q["id"])
        q["submitted"] = sub
        if include_answered or q["status"] == "open":
            items.append(q)
    return items


def summary(root: Path = STATE_ROOT) -> dict:
    items = collect(root, include_answered=True)
    data = load(root)
    open_items = [q for q in items if q["status"] == "open"]
    return {"items": items,
            "counts": {"open": len(open_items), "drafts": sum(1 for q in open_items if q["draft"]),
                       "unanswered": sum(1 for q in open_items if not q["draft"]),
                       "submitted": sum(1 for q in items if q["status"] == "submitted"),
                       "pending": len(pending(root))},
            "last_submit": max((s.get("submitted_at", "") for s in data["submitted"].values()), default="") or None}


# ---------- actions ----------

def answer(root: Path, qid: str, text: str, notes: str = "", by: str | None = None) -> dict:
    qid = qid.upper()
    if not ID.match(qid):
        raise ValueError(f"invalid question ID {qid}; use Q-### or IQ-n.m")
    if not any(q["id"] == qid for q in collect(root)):
        raise ValueError(f"{qid} is not an open question")
    if not text.strip():
        raise ValueError("the answer is empty")
    data = load(root)
    data["drafts"][qid] = {"answer": text.strip()[:5000], "notes": notes.strip()[:10000], "by": by or author(root),
                           "ts": now()}
    save(root, data)
    return data["drafts"][qid]


def discard(root: Path, qid: str) -> None:
    data = load(root)
    data["drafts"].pop(qid.upper(), None)
    save(root, data)


def write_decision(root: Path, q: dict, draft: dict) -> str:
    today = dt.date.today().isoformat()
    path = root / "context" / "team" / f"{today}-decision-{q['id']}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# Decision {q['id']} — {q['title']}\n\n- Answer: {draft['answer']}\n- By: {draft['by']}\n"
                    f"- Date: {today}\n- Source: dashboard questions\n\n## Notes\n\n{draft['notes'] or '—'}\n",
                    encoding="utf-8")
    return path.relative_to(root).as_posix()


def write_interview(root: Path, rows: list[tuple[dict, dict]], who: str) -> str:
    today = dt.date.today().isoformat()
    path = root / "context" / "client" / f"{today}-interview-answers.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = lambda s: s.replace("|", "\\|").replace("\n", "<br>")  # noqa: E731
    table = "".join(f"| {q['id'].removeprefix('IQ-')} | {clean(q['title'])} | {clean(d['answer'])} | "
                    f"{clean(d['notes']) or '—'} |\n" for q, d in rows)
    stamp = dt.datetime.now().strftime("%H:%M")
    block = (f"\n## Answers handed over {today} {stamp} by {who}\n\n| # | Question | Answer | Notes |\n"
             f"|---|---|---|---|\n{table}")
    if not path.exists():
        block = (f"# Client interview — answers\n\nSource: dashboard questions · {INTERVIEW.as_posix()}\n"
                 f"An answer `OK` accepts the proposed default.\n{block}")
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(block)
    return path.relative_to(root).as_posix()


def emit(event_type: str, **fields: str | list[str] | None) -> None:
    try:
        import events  # noqa: PLC0415
        events.emit_event(event_type, **fields)
    except Exception:  # noqa: BLE001 - the activity log must never block an answer
        pass


def submit(root: Path = STATE_ROOT, by: str | None = None, emitter=None) -> dict:  # noqa: ANN001
    """Hand every draft to the agents. Returns the IDs and the files written."""
    data = load(root)
    by = by or author(root)
    open_by_id = {q["id"]: q for q in collect(root)}
    ready = [(open_by_id[qid], d) for qid, d in data["drafts"].items() if qid in open_by_id]
    if not ready:
        return {"ids": [], "files": []}
    stamp = now()
    files = []
    interview = [(q, d) for q, d in ready if q["source"] == "interview"]
    interview_file = write_interview(root, interview, by) if interview else None
    if interview_file:
        files.append(interview_file)
    for q, d in ready:
        file = write_decision(root, q, d) if q["source"] == "decision" else interview_file
        if q["source"] == "decision":
            files.append(file)
        data["submitted"][q["id"]] = d | {"submitted_at": stamp, "submitted_by": by, "file": file, "applied": None}
        data["drafts"].pop(q["id"], None)
    save(root, data)
    ids = [q["id"] for q, _ in ready]
    (emitter or emit)("decision.answered", ids=ids, by=by, platform="dashboard" if emitter else None,
                      note=f"{len(ids)} answer(s) handed to the agents: {', '.join(ids)}"[:200])
    return {"ids": ids, "files": files}


def pending(root: Path = STATE_ROOT) -> list[dict]:
    data = load(root)
    titles = {q["id"]: q["title"] for q in decision_questions(root) + interview_questions(root)}
    return [{**s, "id": qid, "title": titles.get(qid, "")[:300]} for qid, s in sorted(data["submitted"].items())
            if ID.match(qid) and not s.get("applied")]


def mark_applied(root: Path, ids: list[str]) -> list[str]:
    data = load(root)
    done = []
    for qid in (i.upper() for i in ids):
        if qid in data["submitted"] and not data["submitted"][qid].get("applied"):
            data["submitted"][qid]["applied"] = now()
            done.append(qid)
    save(root, data)
    return done


def decisions_snapshot(root: Path) -> dict:
    try:
        state = json.loads((root / ".sdlc" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    gates = {g: v.get("status") for g, v in state.get("gates", {}).items()}
    cps = {c.get("id"): c.get("status") for c in state.get("checkpoints", [])}
    return {"gates": gates, "checkpoints": cps}


# ---------- commands ----------

def cmd_list(a: argparse.Namespace) -> None:
    items = collect(STATE_ROOT, include_answered=a.all)
    if a.json:
        print(json.dumps(items, ensure_ascii=False, indent=1))
        return
    if not items:
        print("no open questions")
    for q in items:
        draft = f"  [draft: {q['draft']['answer'][:60]}]" if q.get("draft") else ""
        print(f"{q['id']:<9} {q['status']:<10} {q['title'][:90]}{draft}")


def cmd_answer(a: argparse.Namespace) -> None:
    try:
        answer(STATE_ROOT, a.id, a.text, a.notes)
    except ValueError as e:
        sys.exit(f"error: {e}")
    print(f"draft saved for {a.id.upper()}; hand it over with: questions.py submit")


def cmd_discard(a: argparse.Namespace) -> None:
    discard(STATE_ROOT, a.id)
    print(f"draft of {a.id.upper()} discarded")


def cmd_submit(a: argparse.Namespace) -> None:
    result = submit(STATE_ROOT, a.by)
    if not result["ids"]:
        print("no draft answers to hand over")
        return
    print(f"handed over: {', '.join(result['ids'])}\nfiles: {', '.join(result['files'])}")


def cmd_pending(a: argparse.Namespace) -> None:
    items = pending(STATE_ROOT)
    if a.json:
        print(json.dumps(items, ensure_ascii=False, indent=1))
        return
    if not items:
        print("no answers waiting to be applied")
    for p in items:
        one_line = lambda s, n: " ".join(str(s or "").split())[:n]  # noqa: E731
        print(f"{p['id']:<9} {one_line(p['answer'], 100)}  (by {one_line(p.get('submitted_by') or '?', 60)}, "
              f"{one_line(p.get('file'), 120)})"
              + (f"\n          notes: {one_line(p['notes'], 200)}" if p.get("notes") else ""))


def cmd_applied(a: argparse.Namespace) -> None:
    done = mark_applied(STATE_ROOT, a.ids)
    print(f"applied: {', '.join(done) or 'nothing new'}")
    if done:
        emit("decision.answered", ids=done, note="answers applied by the orchestrator")


def cmd_wait(a: argparse.Namespace) -> None:
    start = decisions_snapshot(STATE_ROOT)
    deadline = time.monotonic() + a.timeout if a.timeout else None
    while True:
        items = pending(STATE_ROOT)
        if items:
            print("answers handed over: " + ", ".join(p["id"] for p in items)
                  + "\nnext: questions.py pending, apply them, then questions.py applied <IDs>")
            return
        current = decisions_snapshot(STATE_ROOT)
        start = start or current  # no state could be read at the start: the first one that can be is the start
        if current and current != start:  # {}: state.json is missing or cannot be read now; that is no decision
            changed = [k for kind in ("gates", "checkpoints") for k, v in current.get(kind, {}).items()
                       if start.get(kind, {}).get(k) != v]
            print(f"decision recorded: {', '.join(changed) or 'state changed'}; run state.py status")
            return
        if deadline and time.monotonic() > deadline:
            print("timeout: nothing arrived")
            sys.exit(3)
        time.sleep(a.interval)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("list")
    sp.add_argument("--all", action="store_true")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_list)
    sp = sub.add_parser("answer")
    sp.add_argument("id")
    sp.add_argument("text")
    sp.add_argument("--notes", default="")
    sp.set_defaults(fn=cmd_answer)
    sp = sub.add_parser("discard")
    sp.add_argument("id")
    sp.set_defaults(fn=cmd_discard)
    sp = sub.add_parser("submit")
    sp.add_argument("--by")
    sp.set_defaults(fn=cmd_submit)
    sp = sub.add_parser("pending")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_pending)
    sp = sub.add_parser("applied")
    sp.add_argument("ids", nargs="+")
    sp.set_defaults(fn=cmd_applied)
    sp = sub.add_parser("wait")
    sp.add_argument("--timeout", type=float, default=0, help="seconds; 0 waits without limit")
    sp.add_argument("--interval", type=float, default=3)
    sp.set_defaults(fn=cmd_wait)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
