"""Changes made in the working tree and a commit message that follows sdlc/standards/git.md. No commit, no push."""
from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, Depends

from ..common import author, git, settings
from ..config import Settings

router = APIRouter(prefix="/api/git", tags=["git"])
ID = re.compile(r"\b(?:FB|TASK|Q|CP|CR|BUG|UC|REQ|ADR|G[1-3])(?:-\d{3,4})?\b", re.I)
AREAS = [  # (path prefix, type, scope, subject)
    ("docs/04-ux/feedback/", "docs", "ux", "add mockup feedback"),
    ("context/team/", "docs", "context", "record team notes and decisions"),
    ("context/", "docs", "context", "add project materials"),
    ("backlog/", "chore", "backlog", "update task board"),
    (".sdlc/", "chore", "sdlc", "update factory state"),
    ("docs/", "docs", "docs", "update documentation"),
]


def changed(root: Path) -> list[dict]:
    out = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    entries, items = out.split("\0"), []
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        code, path = entry[:2], entry[3:]
        if code[0] in "RC":
            i += 1
        items.append({"path": path, "status": code.strip() or "?", "staged": code[0] not in " ?"})
    return items


def commit_message(files: list[dict]) -> str:
    if not files:
        return ""
    paths = [f["path"] for f in files]
    matched = [a for a in AREAS if any(p.startswith(a[0]) for p in paths)]
    kind, scope, subject = matched[0][1:] if matched else ("chore", "repo", "update project files")
    ids = []
    primary = matched[0][0] if matched else ""
    for p in sorted(paths, key=lambda p: not p.startswith(primary)):
        for m in ID.findall(Path(p).stem):
            if "-" in m and m.upper() not in ids:
                ids.append(m.upper())
    header = f"{kind}({scope}): {subject}"
    if ids and len(header) + len(ids[0]) + 3 <= 72:
        header += f" [{ids[0]}]"
    body = "Changed in the factory dashboard:\n" + "\n".join(f"- {p}" for p in paths[:20])
    if len(paths) > 20:
        body += f"\n- … {len(paths) - 20} more"
    refs = f"\n\nRefs: {', '.join(ids[:10])}" if ids else ""
    return f"{header}\n\n{body}{refs}\n"


@router.get("/status")
def status(s: Settings = Depends(settings)) -> dict:
    files = changed(s.root)
    branch = git(s.root, "symbolic-ref", "--short", "HEAD").strip() or git(s.root, "rev-parse", "--short",
                                                                              "HEAD").strip()
    return {"branch": branch, "user": author(s.root), "files": files, "commit_message": commit_message(files),
            "on_main": branch == "main", "is_repo": bool(git(s.root, "rev-parse", "--git-dir").strip())}
