from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys

from conftest import write
from server.routes.events import activity
from server.watch import topics_for


def test_state_and_overview(client) -> None:
    state = client.get("/api/state").json()
    assert state["initialized"] and state["state"]["project"]["name"] == "Demo"
    assert state["gates"] == {"G1": "ux", "G2": "acceptance", "G3": "deployment"}
    assert state["user"] == "Anna Test"
    ov = client.get("/api/overview").json()
    assert ov["counts"]["REQ"] == 2 and ov["counts"]["UC"] == 1
    assert ov["context"]["new"] == 1


def test_docs_tree_skips_ignored_and_reads_files(client) -> None:
    tree = [f["path"] for f in client.get("/api/docs/tree").json()]
    assert "docs/02-use-cases/UC-001-login.md" in tree
    assert not any("secret-notes" in p for p in tree)
    f = client.get("/api/files", params={"path": "docs/02-use-cases/UC-001-login.md"}).json()
    assert f["kind"] == "markdown" and "Covers: REQ-001" in f["content"]


def test_trace_graph_marks_gaps(client, repo) -> None:
    subprocess.run([sys.executable, "sdlc/tools/state.py", "set-phase", "use-cases"], cwd=repo, check=True,
                   capture_output=True)
    t = client.get("/api/trace").json()
    assert t["phase"] == "use-cases"
    assert "REQ-002 is not covered by any use case" in t["errors"]
    nodes = {n["id"]: n for n in t["nodes"]}
    assert nodes["REQ-002"]["gaps"] == ["no use case"] and nodes["REQ-001"]["gaps"] == []
    assert {"source": "UC-001", "target": "REQ-001"} in t["edges"]


def test_context_note_and_listing(client, repo) -> None:
    r = client.post("/api/context/note", json={"title": "Ustalenia z klientem", "body": "Logowanie SSO",
                                                "kind": "finding"}).json()
    assert r["saved"].startswith("context/team/") and r["saved"].endswith("-ustalenia-z-klientem.md")
    text = (repo / r["saved"]).read_text(encoding="utf-8")
    assert "- Author: Anna Test" in text and "- Type: finding" in text
    files = {f["path"]: f for f in client.get("/api/context").json()["files"]}
    assert files[r["saved"]]["status"] == "new" and files["context/client/brief.md"]["category"] == "client"
    log = client.get("/api/events").json()
    assert log[-1]["type"] == "context.added" and log[-1]["platform"] == "dashboard"


def test_feedback_lifecycle(client, repo) -> None:
    fb = client.get("/api/feedback").json()
    assert [s["path"] for s in fb["screens"]] == ["prototype/index.html", "prototype/login.html"]
    assert fb["prototype_url"] == "http://127.0.0.1:4318/"
    bad = {"screen": "prototype/../x.html", "x": 1, "y": 1, "comment": "abc"}
    assert client.post("/api/feedback", json=bad).status_code == 400
    r = client.post("/api/feedback", json={"screen": "prototype/login.html", "x": 12.5, "y": 40,
                                           "comment": "Przycisk jest za mały"}).json()
    assert r["id"] == "FB-001"
    item = client.get("/api/feedback").json()["items"][0]
    assert item["covers"] == ["UC-001"] and item["x"] == 12.5 and item["status"] == "open"
    item = client.patch("/api/feedback/FB-001", json={"status": "closed", "reply": "OK, dziękuję"}).json()
    assert item["status"] == "closed" and "**Anna Test**" in item["comment"]
    assert subprocess.run([sys.executable, "sdlc/tools/trace_check.py"], cwd=repo).returncode == 0


def test_decisions(client, repo) -> None:
    write(repo, ".sdlc/decisions-pending.md",
          "# Decisions\n\n## Q-001 — Hosting region\n- Category: one-way door #7\n- Blocks: UC-001\n"
          "- Options: A) EU-Central (recommended) B) US-East\n- Recommendation: A\n"
          "- Asked: 2026-10-06 · Status: open\n")
    write(repo, "docs/gates/G1-report.md", "# G1\n")
    d = client.get("/api/decisions").json()
    assert not d["gates"][0]["ready"] and d["waiting"] == 1  # the project is still in intake
    r = client.post("/api/decisions/gates/G1", json={"status": "approved"})
    assert r.status_code == 400 and "follows 'ux'" in r.text
    subprocess.run([sys.executable, "sdlc/tools/state.py", "set-phase", "ux"], cwd=repo, check=True,
                   capture_output=True)
    d = client.get("/api/decisions").json()
    q = d["questions"][0]
    assert q["id"] == "Q-001" and [o["key"] for o in q["options"]] == ["A", "B"] and q["status"] == "open"
    assert d["gates"][0]["ready"] and d["waiting"] == 2
    assert client.post("/api/decisions/questions/Q-001", json={"option": "A", "notes": "- zgoda"}).status_code == 200
    r = client.post("/api/decisions/gates/G1", json={"status": "approved", "notes": "- bez uwag"})
    assert r.status_code == 200, r.text
    state = json.loads((repo / ".sdlc" / "state.json").read_text(encoding="utf-8"))
    assert state["gates"]["G1"]["status"] == "approved" and state["gates"]["G1"]["by"] == "Anna Test"
    d = client.get("/api/decisions").json()
    assert d["waiting"] == 0 and d["questions"][0]["answer_file"]
    assert client.post("/api/decisions/checkpoints/CP-009", json={"status": "accepted"}).status_code == 400


def test_project_settings(client) -> None:
    assert client.patch("/api/project", json={"app_types": ["web", "space"]}).status_code == 400
    p = client.patch("/api/project", json={"app_types": ["web", "api"], "docs_language": "pl"}).json()
    assert p["project"]["app_types"] == ["web", "api"] and p["project"]["docs_language"] == "pl"


def test_backlog_reads_task_files(client, repo) -> None:
    write(repo, "backlog/tasks/task-001 - Login.md",
          "---\nid: TASK-001\ntitle: UC-001 Login\nstatus: In Progress\nlabels:\n  - 'phase:ux'\n"
          "  - 'source:human'\npriority: high\n---\n\n## Description\n\n<!-- SECTION:DESCRIPTION:BEGIN -->\n"
          "Covers: UC-001\n<!-- SECTION:DESCRIPTION:END -->\n\n## Acceptance Criteria\n<!-- AC:BEGIN -->\n"
          "- [x] #1 Shows errors\n- [ ] #2 Locks after 5 tries\n<!-- AC:END -->\n")
    b = client.get("/api/backlog").json()
    t = b["tasks"][0]
    assert t["id"] == "TASK-001" and t["status"] == "In Progress" and t["priority"] == "High"
    assert t["labels"] == ["phase:ux", "source:human"] and t["covers"] == ["UC-001"]
    assert t["acceptance"]["done"] == 1 and t["acceptance"]["total"] == 2
    assert client.patch("/api/backlog/tasks/bad id", json={"status": "Done"}).status_code in (400, 404)


def test_git_status_suggests_standard_commit(client) -> None:
    client.post("/api/feedback", json={"screen": "prototype/login.html", "x": 1, "y": 1, "comment": "Kolor"})
    g = client.get("/api/git/status").json()
    assert g["branch"] in ("main", "HEAD") and g["is_repo"]
    assert g["commit_message"].startswith("docs(ux): add mockup feedback [FB-001]")


def test_activity_pairs_agents_and_flags_silence() -> None:
    now = dt.datetime(2026, 10, 6, 12, 0, tzinfo=dt.timezone.utc)
    log = [
        {"ts": "2026-10-06T11:50:00+00:00", "type": "subagent.start", "session": "s1", "role": "developer"},
        {"ts": "2026-10-06T11:55:00+00:00", "type": "subagent.start", "session": "s1", "role": "qa-engineer"},
        {"ts": "2026-10-06T11:58:00+00:00", "type": "subagent.end", "session": "s1", "role": "developer"},
        {"ts": "2026-10-06T06:00:00+00:00", "type": "subagent.start", "session": "s0", "role": "ux-designer"},
    ]
    a = activity(log, now)
    assert {x["role"]: x["status"] for x in a["agents"]} == {"qa-engineer": "running", "ux-designer": "no-signal"}
    assert {x["id"]: x["status"] for x in a["sessions"]} == {"s1": "active", "s0": "no-signal"}
    assert any(b["label"] == "developer" and b["end"] for b in a["timeline"])


def test_watch_topics(repo) -> None:
    assert "events" in topics_for(repo, repo / ".sdlc" / "events" / "2026-10.jsonl")
    assert {"feedback", "trace"} <= topics_for(repo, repo / "docs" / "04-ux" / "feedback" / "FB-001-x.md")
    assert "backlog" in topics_for(repo, repo / "backlog" / "tasks" / "t.md")
    assert topics_for(repo, repo / "src" / "app.py") == {"git", "trace"}
