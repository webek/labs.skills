"""Specification: docs/ tree, file contents, traceability graph and matrix (from trace_check.py)."""
from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from ..common import list_files, settings, tool
from ..config import Settings
from ..security import resolve

router = APIRouter(prefix="/api", tags=["docs"])
TEXT_LIMIT = 2 * 1024 * 1024
KINDS = {".md": "markdown", ".markdown": "markdown", ".mmd": "mermaid", ".html": "html", ".htm": "html",
         ".png": "image", ".jpg": "image", ".jpeg": "image", ".gif": "image", ".webp": "image", ".svg": "image",
         ".pdf": "pdf", ".txt": "text", ".csv": "text", ".json": "text", ".yaml": "text", ".yml": "text",
         ".feature": "text", ".xml": "text", ".sql": "text", ".log": "text", ".eml": "text", ".puml": "text"}
RAW_CSP = "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox"


def kind_of(path: Path) -> str:
    return KINDS.get(path.suffix.lower(), "binary")


@router.get("/docs/tree")
def docs_tree(s: Settings = Depends(settings)) -> list[dict]:
    return [{"path": f, "kind": kind_of(Path(f))} for f in list_files(s.root, "docs")]


@router.get("/files")
def read_file(path: str, s: Settings = Depends(settings)) -> dict:
    target = resolve(s.root, path)
    if not target.is_file():
        raise HTTPException(404, "file not found")
    kind = kind_of(target)
    info = {"path": path, "kind": kind, "size": target.stat().st_size, "mtime": target.stat().st_mtime}
    if kind in ("markdown", "mermaid", "text", "html"):
        if info["size"] > TEXT_LIMIT:
            raise HTTPException(413, "file too large to display")
        info["content"] = target.read_text(encoding="utf-8", errors="replace")
    return info


@router.get("/files/raw")
def raw_file(path: str, s: Settings = Depends(settings)) -> FileResponse:
    target = resolve(s.root, path)
    if not target.is_file():
        raise HTTPException(404, "file not found")
    media = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if media.startswith("text/html"):
        media = "text/plain"
    return FileResponse(target, media_type=media, headers={"Content-Security-Policy": RAW_CSP},
                        content_disposition_type="inline")


def trace(root: Path) -> dict:
    tc = tool(root, "trace_check")
    phase = tc.current_phase(None)
    errors, model = tc.check(phase)
    nodes: list[dict] = []
    edges: list[dict] = []
    covered_by: dict[str, set[str]] = {}
    for key in ("reqs", "ucs", "adrs", "risks", "mts", "crs", "fbs", "tasks"):
        for it in model[key]:
            nodes.append({"id": it.id, "type": it.id.split("-")[0], "title": it.title, "source": it.source,
                          "status": it.attrs.get("Status", ""), "withdrawn": it.withdrawn})
            for target in sorted(it.covers):
                edges.append({"source": it.id, "target": target})
                covered_by.setdefault(target, set()).add(it.id)
    for uc, files in model["tests"].items():
        node_id = f"TEST:{uc}"
        nodes.append({"id": node_id, "type": "TEST", "title": f"{len(files)} test file(s)",
                      "source": sorted(files)[0], "status": "", "withdrawn": False, "files": sorted(files)})
        edges.append({"source": node_id, "target": uc})
        covered_by.setdefault(uc, set()).add(node_id)
    for n in nodes:
        by = covered_by.get(n["id"], set())
        gaps = []
        if n["type"] == "REQ" and not any(b.startswith("UC-") for b in by):
            gaps.append("no use case")
        if n["type"] == "UC":
            if not any(b.startswith("TEST:") for b in by):
                gaps.append("no automated test")
            if not any(b.startswith("MTS-") for b in by):
                gaps.append("no manual scenario")
        n["gaps"] = [] if n["withdrawn"] else gaps
    matrix = [{"uc": u.id, "title": u.title, "covers": sorted(u.covers),
               "tasks": sorted(model["tasks_by_id"].get(u.id, [])),
               "tests": sorted(model["tests"].get(u.id, [])), "mts": sorted(model["mts_cover"].get(u.id, []))}
              for u in model["ucs"]]
    counts = {"REQ": sum(1 for r in model["reqs"] if r.id.startswith("REQ")),
              "NFR": sum(1 for r in model["reqs"] if r.id.startswith("NFR")),
              "UC": len(model["ucs"]), "ADR": len(model["adrs"]), "RISK": len(model["risks"]),
              "MTS": len(model["mts"]), "CR": len(model["crs"]), "FB": len(model["fbs"]),
              "TASK": len(model["tasks"]), "TEST": sum(len(f) for f in model["tests"].values())}
    return {"phase": phase, "errors": errors, "nodes": nodes, "edges": edges, "matrix": matrix, "counts": counts}


@router.get("/trace")
def get_trace(s: Settings = Depends(settings)) -> dict:
    return trace(s.root)
