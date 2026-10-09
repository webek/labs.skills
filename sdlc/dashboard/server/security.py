"""Session token, Host/Origin checks, security headers, path and secret guards (DESIGN.md, section 6)."""
from __future__ import annotations

import re
import secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .config import Settings

COOKIE = "sdlc_dashboard"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
READ_ROOTS = ("docs", "context", "backlog")
SECRET_NAME = re.compile(r"(^\.env($|\.)|\.(pem|key|pfx|p12|jks|keystore|kdbx)$|^id_(rsa|dsa|ecdsa|ed25519)|"
                         r"^credentials|^secrets?\.|\.tfstate$|^\.npmrc$|^\.pypirc$|^\.netrc$)", re.I)
SECRET_CONTENT = [re.compile(p) for p in (
    rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY",
    rb"\bAKIA[0-9A-Z]{16}\b",
    rb"\bgh[pousr]_[A-Za-z0-9]{36,}\b",
    rb"\bxox[abposr]-[A-Za-z0-9-]{10,}",
    rb"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{32,}",
    rb"\bAIza[0-9A-Za-z_-]{35}\b",
    rb"(?i)\b(?:password|passwd|secret|api[_-]?key|token)\s*[:=]\s*['\"]?[^\s'\"]{12,}",
)]
UNAUTHORIZED_PAGE = ("<!doctype html><meta charset='utf-8'><title>Factory dashboard</title>"
                     "<p>Open the link printed in the terminal by <code>python sdlc/tools/dashboard.py up</code>.</p>")


def panel_csp(s: Settings) -> str:
    frames = " ".join(s.proto_origins)
    return ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            f"font-src 'self' data:; connect-src 'self'; frame-src {frames}; object-src 'none'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'none'")


def install(app: FastAPI, s: Settings) -> None:
    csp = panel_csp(s)

    @app.middleware("http")
    async def guard(request: Request, call_next):  # noqa: ANN001, ANN202
        if request.headers.get("host", "") not in s.hosts:
            return Response("invalid Host header", status_code=400)
        if request.url.path == "/auth":
            given = request.query_params.get("token", "")
            if not secrets.compare_digest(given.encode(), s.token.encode()):
                return HTMLResponse(UNAUTHORIZED_PAGE, status_code=401)
            response = RedirectResponse("/", status_code=303)
            response.set_cookie(COOKIE, s.token, httponly=True, samesite="strict", path="/")
            return response
        cookie = request.cookies.get(COOKIE, "")
        if not secrets.compare_digest(cookie.encode(), s.token.encode()):
            if request.url.path.startswith("/api/"):
                return JSONResponse({"detail": "not authenticated"}, status_code=401)
            return HTMLResponse(UNAUTHORIZED_PAGE, status_code=401)
        if request.method not in SAFE_METHODS and request.headers.get("origin", "") not in s.origins:
            return JSONResponse({"detail": "cross-origin request rejected"}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", csp)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response


def resolve(root: Path, rel: str, allowed: tuple[str, ...] = READ_ROOTS) -> Path:
    """Resolve a repository-relative path; reject traversal, symlinks out of the repo, hidden and secret files."""
    if not rel or "\x00" in rel or Path(rel).is_absolute() or re.match(r"^[A-Za-z]:", rel):
        raise HTTPException(400, "invalid path")
    root = root.resolve()
    target = (root / rel).resolve()
    if not target.is_relative_to(root):
        raise HTTPException(400, "path outside the repository")
    parts = target.relative_to(root).parts
    if not parts or parts[0] not in allowed:
        raise HTTPException(403, f"path not allowed; allowed roots: {', '.join(allowed)}")
    if any(p.startswith(".") for p in parts[1:]) or SECRET_NAME.search(parts[-1]):
        raise HTTPException(403, "hidden or secret file")
    return target


def clean_filename(name: str) -> str:
    original = Path(name.replace("\\", "/")).name.strip()
    base = re.sub(r"[^\w.\- ()]+", "_", original, flags=re.UNICODE).strip(" .")
    if not base or original.startswith(".") or SECRET_NAME.search(original) or SECRET_NAME.search(base):
        raise HTTPException(400, f"file name not allowed: {name!r}")
    return base[:120]


def find_secrets(data: bytes) -> bool:
    return any(p.search(data) for p in SECRET_CONTENT)
