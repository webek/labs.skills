#!/usr/bin/env python3
"""Start the local factory dashboard (stdlib only). Design: sdlc/dashboard/DESIGN.md.

  dashboard.py up [--port 4317] [--no-open]   install on first run, build the UI when changed, start, open browser
  dashboard.py dev [--port 4317]              dashboard development: Vite with live reload + API server
  dashboard.py doctor                         check required tools and project setup
"""
from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backlog_setup  # noqa: E402
import flow  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DASH = ROOT / "sdlc" / "dashboard"
VENV = DASH / ".venv"
WEB = DASH / "web"
BUILD_HASH = DASH / ".build-hash"
VITE_PORT = 5173
MIN_PYTHON = (3, 12)
MIN_NODE = 22


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def digest(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        if p.is_file():
            h.update(p.relative_to(DASH).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def run(cmd: list[str], cwd: Path = DASH, env: dict | None = None) -> None:
    print("  $ " + " ".join(cmd[:4]) + (" …" if len(cmd) > 4 else ""), flush=True)
    if subprocess.run(cmd, cwd=cwd, env=env, check=False).returncode != 0:
        sys.exit(f"error: command failed: {' '.join(cmd[:3])}")


def ensure_python(dev: bool) -> None:
    req = DASH / ("requirements-dev.txt" if dev else "requirements.txt")
    stamp = VENV / ".requirements-hash"
    with_dev = digest([DASH / "requirements.txt", DASH / "requirements-dev.txt"])
    wanted = with_dev if dev else digest([DASH / "requirements.txt"])
    if venv_python().exists() and stamp.exists() and stamp.read_text().strip() in {wanted, with_dev}:
        return
    print("Installing dashboard server dependencies…", flush=True)
    uv = shutil.which("uv")
    if not venv_python().exists():
        run([uv, "venv", str(VENV)] if uv else [sys.executable, "-m", "venv", str(VENV)])
    if uv:
        run([uv, "pip", "install", "--python", str(venv_python()), "-r", str(req)])
    else:
        run([str(venv_python()), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(req)])
    stamp.write_text(wanted)


def npm() -> str:
    exe = shutil.which("npm")
    if not exe:
        sys.exit("error: npm not found; install Node.js 22 LTS or newer: https://nodejs.org")
    return exe


def ensure_web(build: bool) -> None:
    lock = WEB / "package-lock.json"
    stamp = WEB / "node_modules" / ".install-hash"
    wanted = digest([WEB / "package.json", lock])
    if not stamp.exists() or stamp.read_text().strip() != wanted:
        print("Installing dashboard UI dependencies…", flush=True)
        run([npm(), "ci" if lock.exists() else "install", "--no-audit", "--no-fund"], cwd=WEB)
        stamp.write_text(wanted)
    if not build:
        return
    sources = [p for p in (WEB / "src").rglob("*") if p.is_file()]
    sources += [WEB / n for n in ("index.html", "package.json", "package-lock.json", "vite.config.ts",
                                  "tsconfig.json")]
    wanted = digest(sources)
    if (WEB / "dist" / "index.html").exists() and BUILD_HASH.exists() and BUILD_HASH.read_text().strip() == wanted:
        return
    print("Building dashboard UI…", flush=True)
    run([npm(), "run", "build"], cwd=WEB)
    BUILD_HASH.write_text(wanted)


def free_port(preferred: int, avoid: set[int] = frozenset()) -> int:
    for port in [preferred, 0]:
        if port in avoid:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return s.getsockname()[1]
    sys.exit("error: no free port on 127.0.0.1")


def wait_for(port: int, proc: subprocess.Popen, seconds: float = 30) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            sys.exit("error: the dashboard server stopped; see the messages above")
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    sys.exit("error: the dashboard server did not start in time")


def start_server(port: int, dev_origin: str | None) -> tuple[subprocess.Popen, str, int]:
    port = free_port(port)
    proto_port = free_port(port + 1, {port})
    token = secrets.token_urlsafe(32)
    env = {**os.environ, "SDLC_DASHBOARD_TOKEN": token}
    if dev_origin:
        env["SDLC_DASHBOARD_DEV_ORIGIN"] = dev_origin
    proc = subprocess.Popen([str(venv_python()), "-m", "server", "--root", str(ROOT), "--port", str(port),
                             "--proto-port", str(proto_port)], cwd=DASH, env=env)
    wait_for(port, proc)
    return proc, token, port


def supervise(procs: list[subprocess.Popen]) -> None:
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
    print("dashboard stopped")


def cmd_up(a: argparse.Namespace) -> None:
    require_basics()
    ensure_python(dev=False)
    ensure_web(build=True)
    proc, token, port = start_server(a.port, None)
    url = f"http://127.0.0.1:{port}/auth?token={token}"
    print(f"\nFactory dashboard: {url}\nThe link is your session key; do not share it. Stop with Ctrl+C.\n", flush=True)
    if not a.no_open:
        webbrowser.open(url)
    supervise([proc])


def cmd_dev(a: argparse.Namespace) -> None:
    require_basics()
    ensure_python(dev=True)
    ensure_web(build=False)
    origin = f"http://127.0.0.1:{VITE_PORT}"
    proc, token, port = start_server(a.port, origin)
    env = {**os.environ, "DASHBOARD_API": f"http://127.0.0.1:{port}"}
    vite = subprocess.Popen([npm(), "run", "dev", "--", "--host", "127.0.0.1", "--port", str(VITE_PORT),
                             "--strictPort"], cwd=WEB, env=env)
    print(f"\nDashboard (dev): {origin}/auth?token={token}\nStop with Ctrl+C.\n", flush=True)
    supervise([proc, vite])


def version_of(cmd: list[str]) -> str:
    exe = shutil.which(cmd[0])
    if not exe:
        return ""
    try:
        out = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr).strip() else "?"


def node_major() -> int:
    v = version_of(["node", "--version"]).lstrip("v").split(".")[0]
    return int(v) if v.isdigit() else 0


def require_basics() -> None:
    if sys.version_info < MIN_PYTHON:
        sys.exit(f"error: Python {'.'.join(map(str, MIN_PYTHON))}+ required (found {sys.version.split()[0]})")
    if node_major() < MIN_NODE:
        sys.exit(f"error: Node.js {MIN_NODE}+ required; install the LTS from https://nodejs.org")


def cmd_doctor(_: argparse.Namespace) -> None:
    hooks = subprocess.run(["git", "config", "core.hooksPath"], cwd=ROOT, capture_output=True, text=True,
                           check=False).stdout.strip() if shutil.which("git") else ""
    checks = [  # (name, ok, required, detail, fix)
        ("Python", sys.version_info >= MIN_PYTHON, True, sys.version.split()[0], "install Python 3.12+"),
        ("Node.js", node_major() >= MIN_NODE, True, version_of(["node", "--version"]), "install Node.js 22 LTS+"),
        ("npm", bool(shutil.which("npm")), True, version_of(["npm", "--version"]), "comes with Node.js"),
        ("git", bool(shutil.which("git")), True, version_of(["git", "--version"]), "install git"),
        ("Backlog.md", (backlog_setup.version() or (0,)) >= backlog_setup.MIN_VERSION, True,
         version_of(["backlog", "--version"]), backlog_setup.INSTALL_HINT),
        ("uv", bool(shutil.which("uv")), False, version_of(["uv", "--version"]), "optional: faster installs"),
        ("git repository", (ROOT / ".git").exists(), True, str(ROOT), "git init -b main (sdlc/GUIDE.md)"),
        ("git hooks", hooks == "sdlc/hooks", True, hooks or "not set", "git config core.hooksPath sdlc/hooks"),
        ("project state", (ROOT / ".sdlc" / "state.json").exists(), False, ".sdlc/state.json",
         "/sdlc-factory Start … (or state.py init)"),
        ("task board", (ROOT / "backlog" / "config.yml").exists(), False, "backlog/config.yml",
         "python sdlc/tools/backlog_setup.py setup --name <app>"),
        ("collaboration", (ROOT / ".sdlc" / "flow.json").exists(), False, flow.load()["collaboration"],
         "chosen at intake: state.py init --collaboration team|solo"),
        ("gh CLI", bool(shutil.which("gh")), False, version_of(["gh", "--version"]),
         "install GitHub CLI and run gh auth login (PRs, reviews, github_setup.py)"),
    ]
    failed = False
    for name, ok, required, detail, fix in checks:
        mark = "ok  " if ok else ("FAIL" if required else "warn")
        failed |= required and not ok
        print(f"  {mark} {name:<15} {detail or 'not found'}" + ("" if ok else f"  -> {fix}"))
    sys.exit(1 if failed else 0)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("up")
    sp.add_argument("--port", type=int, default=4317)
    sp.add_argument("--no-open", action="store_true")
    sp.set_defaults(fn=cmd_up)
    sp = sub.add_parser("dev")
    sp.add_argument("--port", type=int, default=4317)
    sp.set_defaults(fn=cmd_dev)
    sub.add_parser("doctor").set_defaults(fn=cmd_doctor)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
