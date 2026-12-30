from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import sys

from conftest import REPO, write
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


def reach(repo, phase: str) -> None:
    """Complete every phase before `phase`: set-phase does not skip one."""
    for before in ("intake", "discovery", "requirements", "use-cases", "architecture"):
        if before == phase:
            return
        subprocess.run([sys.executable, "sdlc/tools/state.py", "complete-phase", before], cwd=repo, check=True,
                       capture_output=True)


def test_trace_graph_marks_gaps(client, repo) -> None:
    reach(repo, "use-cases")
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
    reach(repo, "ux")
    d = client.get("/api/decisions").json()
    q = d["questions"][0]
    assert q["id"] == "Q-001" and [o["key"] for o in q["options"]] == ["A", "B"] and q["status"] == "open"
    assert d["gates"][0]["ready"] and d["waiting"] == 2
    assert client.post("/api/decisions/questions/Q-001", json={"option": "A"}).status_code in (404, 405)  # removed
    assert client.put("/api/questions/Q-001/draft", json={"answer": "A", "notes": "- zgoda"}).status_code == 200
    assert client.post("/api/questions/submit").json()["ids"] == ["Q-001"]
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


def test_backlog_reads_a_task_file_with_a_byte_order_mark(client, repo) -> None:
    write(repo, "backlog/tasks/task-001 - Mark.md", "\ufeff---\nid: TASK-001\ntitle: Mark\nstatus: To Do\n---\n")
    assert [t["id"] for t in client.get("/api/backlog").json()["tasks"]] == ["TASK-001"]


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


def harness_log(repo, lines: list[str]) -> None:
    for old in (repo / ".sdlc" / "events").glob("*.jsonl"):
        old.unlink()
    write(repo, ".sdlc/events/2026-10.jsonl", "\n".join(lines) + "\n")


def ev(ts: str, platform: str, kind: str = "note", **extra: str) -> str:
    return json.dumps({"ts": ts, "type": kind, "platform": platform, **extra})


def test_harness_switches_without_autopilot(client, repo) -> None:
    harness_log(repo, [
        ev("2025-10-17T10:00:00+00:00", "claude-code"),
        'de-code", "phase": "ux"}',  # torn concurrent write
        ev("2025-10-19T17:21:13+00:00", "factory-droid", "harness.switch", note="handoff taken by factory-droid"),
        ev("2025-10-19T17:23:28+00:00", "unknown"),
        ev("2025-10-19T18:00:00+00:00", "droid"),
        'n"}',
        ev("2025-10-20T13:33:07+00:00", "claude-code", "harness.switch", note="handoff taken by claude-code"),
    ])
    h = client.get("/api/events/harness").json()
    assert [(s["from"], s["to"]) for s in h["switches"]] == [("claude-code", "factory"), ("factory", "claude-code")]
    assert [s["platform"] for s in h["segments"]] == ["claude-code", "factory", "claude-code"]
    assert h["current"]["platform"] == "claude-code" and h["current"]["state"] == "idle"  # a year ago
    assert h["malformed"] == 2 and h["events"] == {"claude-code": 2, "factory": 2}
    assert h["handoff"]["taken_by"] is None
    stats = client.get("/api/events/stats").json()
    assert stats["malformed"] == 2 and stats["total"] == 5
    assert len(client.get("/api/events").json()) == 5  # the other readers skip the torn lines too
    assert client.get("/api/overview").status_code == 200


def test_harness_working_now_follows_recent_events_and_autopilot(client, repo) -> None:
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    stamp = lambda minutes: (now - dt.timedelta(minutes=minutes)).isoformat()  # noqa: E731
    harness_log(repo, [ev(stamp(120), "claude-code"), ev(stamp(5), "droid", "subagent.end")])
    current = client.get("/api/events/harness").json()["current"]
    assert (current["platform"], current["label"], current["state"]) == ("factory", "Factory Droid", "working")
    harness_log(repo, [ev(stamp(200), "factory")])
    assert client.get("/api/events/harness").json()["current"]["state"] == "idle"
    write(repo, ".sdlc/usage/autopilot.json", json.dumps({"ts": stamp(1), "state": "running", "harness": "codex",
                                                          "round": 3}))
    current = client.get("/api/events/harness").json()["current"]
    assert (current["platform"], current["state"], current["source"]) == ("codex", "working", "autopilot")
    write(repo, ".sdlc/usage/autopilot.json", json.dumps({"ts": stamp(600), "state": "running", "harness": "codex"}))
    assert client.get("/api/events/harness").json()["current"]["platform"] == "factory"  # a dead autopilot is ignored


def test_watch_topics(repo) -> None:
    assert "events" in topics_for(repo, repo / ".sdlc" / "events" / "2026-10.jsonl")
    assert {"feedback", "trace"} <= topics_for(repo, repo / "docs" / "04-ux" / "feedback" / "FB-001-x.md")
    assert "backlog" in topics_for(repo, repo / "backlog" / "tasks" / "t.md")
    assert topics_for(repo, repo / "src" / "app.py") == {"git", "trace"}


def test_questions_draft_auto_submit_and_pending(client, repo) -> None:
    write(repo, ".sdlc/decisions-pending.md",
          "## Q-001 — Region\n- Options: A) EU B) US\n- Recommendation: A\n- Asked: 2026-10-06 · Status: open\n")
    write(repo, "docs/00-discovery/interview.md",
          "# Interview\n\n## 1. Goals\n\n| # | Priority | Question | Proposed default | Answer |\n|---|---|---|---|---|\n"
          "| 1.1 | must | Which problem? | Invoices | |\n")
    data = client.get("/api/questions").json()
    assert [q["id"] for q in data["items"]] == ["Q-001", "IQ-1.1"] and data["counts"]["unanswered"] == 2
    assert client.get("/api/overview").json()["questions_open"] == 2
    assert client.put("/api/questions/Q-009/draft", json={"answer": "A"}).status_code == 400
    r = client.put("/api/questions/Q-001/draft", params={"auto_submit": True}, json={"answer": "A) EU", "notes": "RODO"})
    assert r.json()["submitted"] is None  # IQ-1.1 is still unanswered
    assert client.post("/api/questions/submit").json()["ids"] == ["Q-001"]  # hand over what is ready
    r = client.put("/api/questions/IQ-1.1/draft", params={"auto_submit": True}, json={"answer": "OK"})
    assert r.json()["submitted"]["ids"] == ["IQ-1.1"]
    data = client.get("/api/questions").json()
    assert data["counts"] == {"open": 0, "drafts": 0, "unanswered": 0, "submitted": 2, "pending": 2}
    assert client.post("/api/questions/submit").status_code == 400
    log = client.get("/api/events").json()
    assert any(e["type"] == "decision.answered" and e.get("platform") == "dashboard" for e in log)
    assert client.get("/api/decisions").json()["questions"][0]["answer_file"]


def test_usage_endpoints(client, repo, monkeypatch, tmp_path) -> None:
    home = tmp_path / "claude-home"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    usage = __import__("server.common", fromlist=["tool"]).tool(repo, "usage")
    project = home / "projects" / usage.encode(repo.resolve())
    project.mkdir(parents=True)
    ts = dt.datetime.now(dt.timezone.utc).isoformat()
    (project / "s1.jsonl").write_text(json.dumps({"type": "assistant", "timestamp": ts, "message": {
        "id": "m1", "model": "claude-opus-5-5", "usage": {"input_tokens": 1000, "output_tokens": 500}}}) + "\n",
        encoding="utf-8")
    data = client.get("/api/usage", params={"days": 1}).json()
    assert data["totals"]["calls"] == 1 and data["models"][0]["model"] == "claude-opus-5-5"
    assert abs(data["totals"]["cost"] - 0.014) < 1e-9
    limits = client.get("/api/usage/limits").json()
    assert limits["available"] is False and limits["paused"] is None


def test_watch_topics_for_new_files(repo) -> None:
    assert "usage" in topics_for(repo, repo / ".sdlc" / "usage" / "live.json")
    assert "questions" in topics_for(repo, repo / ".sdlc" / "answers.json")
    assert "questions" in topics_for(repo, repo / "docs" / "00-discovery" / "interview.md")


def test_tools_load_safely_in_parallel(repo) -> None:
    """Routes run in a thread pool; loading tools that import siblings must not race on sys.modules."""
    from concurrent.futures import ThreadPoolExecutor

    from server import common

    names = ["usage", "questions", "events", "backlog_setup", "flow"] * 4
    for _ in range(5):
        for key in [k for k in common._modules if k[0] == str(repo)]:
            del common._modules[key]
        with ThreadPoolExecutor(max_workers=8) as pool:
            modules = list(pool.map(lambda n: common.tool(repo, n), names))
        assert all(m is not None for m in modules)


def test_usage_reports_harnesses_policy_and_handoff(client, repo, monkeypatch, tmp_path) -> None:
    shutil.copy(REPO / "sdlc" / "models.json", repo / "sdlc" / "models.json")
    shutil.copy(REPO / "sdlc" / "harnesses.json", repo / "sdlc" / "harnesses.json")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-home"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    data = client.get("/api/usage").json()
    assert [h["name"] for h in data["harnesses"]] == ["claude", "codex", "copilot"]
    roles = {r["role"]: r for r in data["policy"]["roles"]}
    assert roles["orchestrator"]["tier"] == "standard" and roles["orchestrator"]["codex"]["model"]
    assert data["handoff"]["file"] is None
    orchestrator = next(r for r in data["roles"] if r["role"] == "orchestrator")
    standard = json.loads((REPO / "sdlc" / "models.json").read_text(encoding="utf-8"))["tiers"]["standard"]["claude"]
    assert (orchestrator["tier"], orchestrator["configured"]) == ("standard", standard["model"])  # policy in the server
    assert "harnesses" in client.get("/api/usage/limits").json()
