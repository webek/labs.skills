"""Run the panel and the prototype server on 127.0.0.1. Started by sdlc/tools/dashboard.py (token via environment)."""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

import uvicorn

from .app import create_app, create_prototype_app
from .config import HOST, Settings


async def serve(s: Settings) -> None:
    common = {"host": HOST, "log_level": "warning", "access_log": False, "proxy_headers": False,
              "server_header": False}
    panel = uvicorn.Server(uvicorn.Config(create_app(s), port=s.port, **common))
    proto = uvicorn.Server(uvicorn.Config(create_prototype_app(s), port=s.proto_port, lifespan="off", **common))
    await asyncio.gather(panel.serve(), proto.serve())


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m server")
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--proto-port", type=int, required=True)
    a = ap.parse_args()
    token = os.environ.get("SDLC_DASHBOARD_TOKEN", "")
    if len(token) < 32:
        sys.exit("SDLC_DASHBOARD_TOKEN is missing; start the dashboard with: python sdlc/tools/dashboard.py up")
    root = a.root.resolve()
    if not (root / "sdlc" / "tools" / "state.py").exists():
        sys.exit(f"not a factory repository: {root}")
    s = Settings(root=root, port=a.port, proto_port=a.proto_port, token=token,
                 dev_origin=os.environ.get("SDLC_DASHBOARD_DEV_ORIGIN") or None)
    try:
        asyncio.run(serve(s))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
