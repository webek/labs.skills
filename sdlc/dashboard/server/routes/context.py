"""Context inbox: list with processing status (context.py), uploads, team notes."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from ..common import author, settings, slugify, today, tool
from ..config import Settings
from ..security import SECRET_NAME, clean_filename, find_secrets

router = APIRouter(prefix="/api/context", tags=["context"])
CATEGORIES = ("client", "team", "reference")


class Note(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=1, max_length=100_000)
    kind: Literal["note", "finding"] = "note"


def unique(path: Path) -> Path:
    n, candidate = 2, path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}-{n}{path.suffix}")
        n += 1
    return candidate


@router.get("")
def list_context(s: Settings = Depends(settings)) -> dict:
    ctx = tool(s.root, "context")
    pending = ctx.scan()
    index = ctx.load_index()["files"]
    files = []
    for key, p in ctx.current_files().items():
        if SECRET_NAME.search(p.name):
            continue
        parts = Path(key).parts
        status = "new" if key in pending["new"] else "changed" if key in pending["changed"] else "processed"
        info = index.get(key, {}) if status == "processed" else {}
        files.append({"path": key, "category": parts[1] if len(parts) > 2 else "unsorted",
                      "size": p.stat().st_size, "mtime": p.stat().st_mtime, "status": status,
                      "needs_export": key in pending["export"], "unsorted": key in pending["unsorted"],
                      "used_in": info.get("used_in", ""), "note": info.get("note", ""),
                      "processed": info.get("processed", ""), "phase": info.get("phase", "")})
    return {"files": files, "removed": pending["removed"],
            "counts": {k: len(v) for k, v in pending.items()} | {"total": len(files)}}


@router.post("/upload")
async def upload(category: str = Form(...), folder: str = Form(""), files: list[UploadFile] = File(...),
                 s: Settings = Depends(settings)) -> dict:
    if category not in CATEGORIES:
        raise HTTPException(400, f"category must be one of {', '.join(CATEGORIES)}")
    sub = "/".join(slugify(part, 8) for part in folder.replace("\\", "/").split("/") if re.search(r"\w", part))
    target_dir = s.root / "context" / category / sub if sub else s.root / "context" / category
    prepared: list[tuple[str, bytes]] = []
    for f in files:
        name = clean_filename(f.filename or "")
        data = await f.read(s.max_upload + 1)
        if len(data) > s.max_upload:
            raise HTTPException(413, f"{name}: larger than {s.max_upload // (1024 * 1024)} MB")
        if find_secrets(data):
            raise HTTPException(422, f"{name}: looks like it contains a secret (key, token, password); "
                                     "remove it and upload again. Secrets never go into the repository.")
        prepared.append((name, data))
    target_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    events = tool(s.root, "events")
    for name, data in prepared:
        path = unique(target_dir / name)
        path.write_bytes(data)
        key = path.relative_to(s.root).as_posix()
        saved.append(key)
        events.emit_event("context.added", by=author(s.root), note=key, platform="dashboard")
    return {"saved": saved}


@router.post("/note")
def add_note(note: Note, s: Settings = Depends(settings)) -> dict:
    who = author(s.root)
    path = unique(s.root / "context" / "team" / f"{today()}-{slugify(note.title)}.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {note.title.strip()}\n\n- Author: {who}\n- Date: {today()}\n- Type: {note.kind}\n\n"
                    f"{note.body.strip()}\n", encoding="utf-8")
    key = path.relative_to(s.root).as_posix()
    tool(s.root, "events").emit_event("context.added", by=who, note=key, platform="dashboard")
    return {"saved": key}
