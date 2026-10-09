from __future__ import annotations

from conftest import PANEL, TOKEN, write


def test_requires_token(anon) -> None:
    assert anon.get("/api/state").status_code == 401
    assert anon.get("/").status_code == 401
    assert anon.get("/auth?token=wrong").status_code == 401


def test_token_exchange_sets_strict_cookie(anon) -> None:
    r = anon.get(f"/auth?token={TOKEN}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert anon.get("/api/state").status_code == 200


def test_rejects_foreign_host(client) -> None:
    assert client.get("/api/state", headers={"Host": "evil.example:4317"}).status_code == 400
    assert client.get("/api/state", headers={"Host": "127.0.0.1:9999"}).status_code == 400


def test_writes_require_same_origin(client) -> None:
    body = {"title": "Meeting notes", "body": "text"}
    assert client.post("/api/context/note", json=body, headers={"Origin": "http://evil.example"}).status_code == 403
    del client.headers["Origin"]
    assert client.post("/api/context/note", json=body).status_code == 403
    assert client.post("/api/context/note", json=body, headers={"Origin": PANEL}).status_code == 200


def test_security_headers(client) -> None:
    r = client.get("/api/state")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "http://127.0.0.1:4318" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"


def test_path_guards(client, repo) -> None:
    write(repo, "docs/.env", "X=1")
    write(repo, "docs/key.pem", "x")
    for path in ["../secret.txt", "docs/../../x", ".sdlc/state.json", "sdlc/tools/state.py", "docs/.env",
                 "docs/key.pem", "C:/Windows/win.ini", "/etc/passwd"]:
        assert client.get("/api/files", params={"path": path}).status_code in (400, 403), path
    assert client.get("/api/files", params={"path": "docs/02-use-cases/UC-001-login.md"}).status_code == 200


def test_raw_files_are_sandboxed(client) -> None:
    r = client.get("/api/files/raw", params={"path": "docs/04-ux/prototype/login.html"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert "sandbox" in r.headers["content-security-policy"]


def test_upload_limits(client, repo) -> None:
    files = {"files": ("aws.txt", b"key AKIAABCDEFGHIJKLMNOP", "text/plain")}
    assert client.post("/api/context/upload", data={"category": "client"}, files=files).status_code == 422
    files = {"files": (".env", b"A=1", "text/plain")}
    assert client.post("/api/context/upload", data={"category": "client"}, files=files).status_code == 400
    files = {"files": ("ok.md", b"hello", "text/plain")}
    assert client.post("/api/context/upload", data={"category": "secrets"}, files=files).status_code == 400
    r = client.post("/api/context/upload", data={"category": "client", "folder": "../../x"}, files=files)
    assert r.status_code == 200
    assert r.json()["saved"] == ["context/client/x/ok.md"]


def test_prototype_is_isolated(proto) -> None:
    r = proto.get("/login.html")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    assert csp.startswith("sandbox allow-scripts") and "connect-src 'none'" in csp
    assert "frame-ancestors http://127.0.0.1:4317" in csp
    assert proto.get("/login.html", headers={"Host": "evil:4318"}).status_code == 400
    assert proto.post("/login.html").status_code == 405
