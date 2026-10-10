from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

DASHBOARD = Path(__file__).resolve().parents[1]
REPO = DASHBOARD.parents[1]
sys.path.insert(0, str(DASHBOARD))

from server.app import create_app, create_prototype_app  # noqa: E402
from server.config import Settings  # noqa: E402

TOKEN = "t" * 40
PANEL = "http://127.0.0.1:4317"


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    shutil.copytree(REPO / "sdlc" / "tools", tmp_path / "sdlc" / "tools",
                    ignore=shutil.ignore_patterns("__pycache__", "tests"))
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Anna Test"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "anna@example.com"], cwd=tmp_path, check=True)
    subprocess.run([sys.executable, "sdlc/tools/state.py", "init", "--name", "Demo", "--client", "ACME",
                    "--collaboration", "solo", "--skip-backlog"], cwd=tmp_path, check=True, capture_output=True)
    write(tmp_path, "docs/01-requirements/requirements.md",
          "# Requirements\n\n## REQ-001 — Login\n- Acceptance: user logs in\n\n## REQ-002 — Logout\n- Acceptance: ok\n")
    write(tmp_path, "docs/02-use-cases/UC-001-login.md", "# UC-001 — Login\n- Covers: REQ-001\n")
    write(tmp_path, "docs/04-ux/prototype/index.html", "<title>Index</title><main data-uc=\"UC-001\"></main>")
    write(tmp_path, "docs/04-ux/prototype/login.html", "<title>Login screen</title><main data-uc=\"UC-001\">")
    write(tmp_path, "context/client/brief.md", "# Idea\n")
    write(tmp_path, ".gitignore", "secret-notes/\n")
    write(tmp_path, "docs/secret-notes/x.md", "ignored")
    return tmp_path


def make_settings(root: Path) -> Settings:
    return Settings(root=root, port=4317, proto_port=4318, token=TOKEN, web_dist=root / "no-dist")


@pytest.fixture
def anon(repo: Path) -> TestClient:
    return TestClient(create_app(make_settings(repo), watch_files=False), base_url=PANEL)


@pytest.fixture
def client(anon: TestClient) -> TestClient:
    assert anon.get(f"/auth?token={TOKEN}", follow_redirects=False).status_code == 303
    anon.headers["Origin"] = PANEL
    return anon


@pytest.fixture
def proto(repo: Path) -> TestClient:
    return TestClient(create_prototype_app(make_settings(repo)), base_url="http://127.0.0.1:4318")
