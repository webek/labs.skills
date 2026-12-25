from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from conftest import write
from server.routes.live import utf8_cut
from server.watch import topics_for


def run_record(repo, run_id: str, **fields) -> None:
    record = {"id": run_id, "task": "TASK-001", "title": "Login", "role": "developer", "harness": "codex",
              "model": "gpt-6.1-sol", "tier": "standard", "status": "ok", "start": "2026-10-20T10:00:00+00:00",
              "end": "2026-10-20T10:05:00+00:00", "pid": None, "cwd": str(repo), "exit": 0,
              "tokens": {"input": 1, "output": 2, "cache_read": 0, "cache_write": 0}, "cost_usd": 0.01, "calls": 1,
              "last_message": "done", "log": f".sdlc/runs/{run_id}.log", **fields}
    write(repo, f".sdlc/runs/{run_id}.json", json.dumps(record))


def test_live_shows_presence_runs_and_events(client, repo) -> None:
    empty = client.get("/api/live").json()
    assert empty["presence"] == [] and empty["preferred"] is None and empty["runs"] == [] and empty["recent_runs"] == []
    subprocess.run([sys.executable, "sdlc/tools/presence.py", "claim", "--by", "codex", "--session", "c-1",
                    "--task", "TASK-001"], cwd=repo, check=True, capture_output=True)
    alive = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        run_record(repo, "R-002", status="running", pid=alive.pid, start="2026-10-20T11:00:00+00:00", end=None)
        run_record(repo, "R-003", status="running", pid=2_000_000_000, start="2026-10-20T12:00:00+00:00", end=None)
        run_record(repo, "R-001")
        write(repo, ".sdlc/runs/not-json.json", "{")
        write(repo, ".sdlc/runs/test-20261020T130000.json", json.dumps(
            {"id": "test-20261020T130000", "kind": "capture", "status": "ok", "start": "2026-10-20T13:00:00+00:00"}))
        live = client.get("/api/live").json()
        assert [(p["harness"], p["session"], p["task"]) for p in live["presence"]] == [("codex", "c-1", "TASK-001")]
        assert [r["id"] for r in live["runs"]] == ["R-002"]
        assert [(r["id"], r["status"]) for r in live["recent_runs"]] == [("R-003", "killed"), ("R-001", "ok")]
        assert any(e["type"] == "presence.claim" for e in live["events"])
        assert [r["id"] for r in client.get("/api/runs?limit=2").json()] == ["R-003", "R-002"]
        assert client.get("/api/runs/R-001").json()["title"] == "Login"
        assert client.get("/api/runs/R-404").status_code == 404
        assert client.get("/api/runs/..%2Fstate").status_code == 404
    finally:
        alive.kill()
        alive.wait()


def test_run_log_is_read_in_chunks(client, repo) -> None:
    run_record(repo, "R-010", status="running", pid=os.getpid(), end=None)
    first = client.get("/api/runs/R-010/log").json()
    assert first == {"offset": 0, "text": "", "done": False}
    (repo / ".sdlc" / "runs" / "R-010.log").write_bytes("line 1\nzażółć\n".encode())
    chunk = client.get("/api/runs/R-010/log?offset=0").json()
    assert chunk["text"] == "line 1\nzażółć\n" and not chunk["done"]
    assert chunk["offset"] == len("line 1\nzażółć\n".encode())
    run_record(repo, "R-010", status="ok")
    rest = client.get(f"/api/runs/R-010/log?offset={chunk['offset']}").json()
    assert rest == {"offset": chunk["offset"], "text": "", "done": True}
    write(repo, ".sdlc/runs/R-010.log", "x" * (70 * 1024))
    big = client.get("/api/runs/R-010/log").json()
    assert big["offset"] == 64 * 1024 and not big["done"]
    assert client.get(f"/api/runs/R-010/log?offset={big['offset']}").json()["done"]
    assert utf8_cut("aż".encode()[:-1]) == b"a" and utf8_cut("aż".encode()) == "aż".encode()


def test_preferred_harness_can_be_set_from_the_panel(client, anon, repo) -> None:
    assert client.post("/api/presence/preferred", json={"harness": "openai-codex"}).json() == {"preferred": "codex"}
    assert client.get("/api/live").json()["preferred"] == "codex"
    assert client.post("/api/presence/preferred", json={"harness": "droid"}).status_code == 400  # retired
    assert client.post("/api/presence/preferred", json={"harness": "vim"}).status_code == 400
    assert client.post("/api/presence/preferred", json={"harness": None}).json() == {"preferred": None}
    state = json.loads((repo / ".sdlc" / "active.json").read_text(encoding="utf-8"))
    assert state["preferred"] is None
    client.headers["Origin"] = "http://evil.example"
    assert client.post("/api/presence/preferred", json={"harness": "codex"}).status_code == 403


def test_a_preferred_harness_that_was_not_saved_is_reported(client, repo) -> None:
    active = repo / ".sdlc" / "active.json"
    active.unlink(missing_ok=True)
    active.mkdir()  # a folder in its place cannot be read as a file on any platform
    response = client.post("/api/presence/preferred", json={"harness": "codex"})
    assert response.status_code == 503
    assert re.fullmatch(r"active\.json was not saved: \w[\w ]+", response.json()["detail"])
    assert response.headers["X-Content-Type-Options"] == "nosniff" and response.headers["Cache-Control"] == "no-store"
    assert "Content-Security-Policy" in response.headers
    active.rmdir()
    assert client.post("/api/presence/preferred", json={"harness": "codex"}).json() == {"preferred": "codex"}


def test_live_watch_topics(repo) -> None:
    assert {"live", "usage"} <= topics_for(repo, repo / ".sdlc" / "active.json")
    assert {"live", "runs"} <= topics_for(repo, repo / ".sdlc" / "runs" / "R-001.json")
    assert "live" in topics_for(repo, repo / ".sdlc" / "events" / "2026-10.jsonl")
