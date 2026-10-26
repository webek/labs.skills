"""Helpers shared by the routes: factory tools, authors, Markdown attribute parsing."""
from __future__ import annotations

import datetime as dt
import getpass
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import threading
import unicodedata
from pathlib import Path
from types import ModuleType

from fastapi import HTTPException, Request

from .config import Settings

_modules: dict[tuple[str, str], ModuleType] = {}
_load_lock = threading.Lock()
ATTR_LINE = re.compile(r"^\s*[-*]\s+\**(?P<k>[A-Z][A-Za-z ]{1,30})\**\s*:\s*(?P<v>.*)$")


def settings(request: Request) -> Settings:
    return request.app.state.settings


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def today() -> str:
    return dt.date.today().isoformat()


TOOL_SIBLINGS = ("paths", "flow", "backlog_setup", "events", "questions", "usage", "models", "handoff",
                 "stop_check", "autopilot", "presence")  # modules the tools import from each other


def tool(root: Path, name: str) -> ModuleType:
    """Load sdlc/tools/<name>.py of this project; each root gets its own module so ROOT is correct.

    The tools import siblings by plain name (`from paths import ...`). Those are loaded fresh from this
    root's sdlc/tools and removed from sys.modules afterwards, so another root never reuses them.
    Loading is serialized: routes run in a thread pool and concurrent loads would race on sys.modules.
    """
    key = (str(root), name)
    if key in _modules:
        return _modules[key]
    with _load_lock:
        return _load(root, name, key)


def _load(root: Path, name: str, key: tuple[str, str]) -> ModuleType:
    if key not in _modules:
        path = root / "sdlc" / "tools" / f"{name}.py"
        digest = hashlib.sha1(str(root).encode()).hexdigest()[:10]
        spec = importlib.util.spec_from_file_location(f"sdlc_tool_{name}_{digest}", path)
        if spec is None or spec.loader is None:
            raise HTTPException(500, f"factory tool not found: sdlc/tools/{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        saved = {n: sys.modules.pop(n) for n in TOOL_SIBLINGS if n in sys.modules}
        sys.path.insert(0, str(path.parent))
        try:
            spec.loader.exec_module(module)
        finally:
            while str(path.parent) in sys.path:
                sys.path.remove(str(path.parent))
            for n in TOOL_SIBLINGS:
                sys.modules.pop(n, None)
            sys.modules.update(saved)
        _modules[key] = module
    return _modules[key]


def run_tool(root: Path, script: str, *args: str) -> str:
    """Run a factory tool as a process with an argument list (never through a shell)."""
    p = subprocess.run([sys.executable, str(root / "sdlc" / "tools" / script), *args], cwd=root,
                       capture_output=True, text=True, encoding="utf-8", check=False)
    if p.returncode != 0:
        message = (p.stderr or p.stdout).strip().splitlines()
        raise HTTPException(400, message[-1] if message else f"{script} failed")
    return p.stdout.strip()


def git(root: Path, *args: str) -> str:
    try:
        p = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=False)
    except OSError:
        return ""
    return p.stdout if p.returncode == 0 else ""


def list_files(root: Path, prefix: str) -> list[str]:
    """Repository-relative files under prefix, without git-ignored and hidden ones."""
    base = root / prefix
    if not base.is_dir():
        return []
    if git(root, "rev-parse", "--is-inside-work-tree").strip() == "true":
        out = git(root, "ls-files", "-co", "--exclude-standard", "-z", "--", prefix)
        files = [f for f in out.split("\0") if f and (root / f).is_file()]
    else:
        files = [p.relative_to(root).as_posix() for p in base.rglob("*") if p.is_file()]
    return sorted(f for f in files if not any(part.startswith(".") for part in Path(f).parts[1:]))


def author(root: Path) -> str:
    return git(root, "config", "user.name").strip() or getpass.getuser()


def read_json(path: Path, default: object = None) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def slugify(text: str, words: int = 5) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    parts = re.findall(r"[a-z0-9]+", ascii_text.lower())
    return "-".join(parts[:words]) or "item"


def header_attrs(text: str) -> dict[str, str]:
    """`- Key: value` lines before the first `## ` section."""
    attrs: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("## "):
            break
        m = ATTR_LINE.match(line)
        if m and m["k"] not in attrs:
            attrs[m["k"]] = m["v"].strip()
    return attrs


def sections(text: str) -> dict[str, str]:
    out: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            out[current] = []
        elif current is not None:
            out[current].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def title_of(text: str, fallback: str) -> str:
    return next((line.lstrip("# ").strip() for line in text.splitlines() if line.startswith("# ")), fallback)
