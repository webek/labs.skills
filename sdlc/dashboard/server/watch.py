"""File watcher: repository changes become SSE topics so the browser refreshes only what changed."""
from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from pathlib import Path

from watchfiles import DefaultFilter, awatch

IGNORED_DIRS = {"node_modules", ".venv", "venv", "dist", "build", "__pycache__", ".git", "bin", "obj",
                "coverage", ".next", "target"}
DASHBOARD_DIR = Path(__file__).resolve().parents[1]
HEARTBEAT_SECONDS = 15


def topics_for(root: Path, path: Path) -> set[str]:
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return set()
    topics = {"git"}
    rules = [
        (".sdlc/state.json", {"state", "decisions", "overview", "trace"}),
        (".sdlc/events/", {"events", "overview", "usage", "live"}),
        (".sdlc/active", {"live", "usage"}),
        (".sdlc/runs/", {"live", "runs"}),
        (".sdlc/usage/", {"usage"}),
        (".sdlc/handoff.md", {"usage"}),
        (".sdlc/answers.json", {"questions", "decisions", "overview"}),
        (".sdlc/decisions-pending.md", {"decisions", "questions", "overview"}),
        (".sdlc/context-index.json", {"context", "overview"}),
        ("context/team/", {"context", "decisions", "questions", "overview"}),
        ("context/", {"context", "overview"}),
        ("docs/04-ux/feedback/", {"feedback", "trace", "overview"}),
        ("docs/04-ux/prototype/", {"prototype", "docs"}),
        ("docs/gates/", {"decisions", "docs"}),
        ("docs/00-discovery/interview.md", {"questions", "docs", "overview"}),
        ("docs/", {"docs", "trace", "overview"}),
        ("backlog/", {"backlog", "trace", "overview"}),
    ]
    for prefix, extra in rules:
        if rel == prefix or rel.startswith(prefix):
            return topics | extra
    return topics | {"trace"}


class Hub:
    """Fan-out of change topics to every connected browser tab."""

    def __init__(self) -> None:
        self._queues: set[asyncio.Queue[set[str]]] = set()

    def publish(self, topics: set[str]) -> None:
        for q in list(self._queues):
            q.put_nowait(topics)

    async def subscribe(self, is_disconnected) -> AsyncIterator[str]:  # noqa: ANN001
        q: asyncio.Queue[set[str]] = asyncio.Queue()
        self._queues.add(q)
        try:
            yield "retry: 3000\n\n"
            while not await is_disconnected():
                try:
                    topics = await asyncio.wait_for(q.get(), HEARTBEAT_SECONDS)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"event: change\ndata: {json.dumps(sorted(topics))}\n\n"
        finally:
            self._queues.discard(q)


class RepoFilter(DefaultFilter):
    def __call__(self, change, path: str) -> bool:  # noqa: ANN001
        p = Path(path)
        return (super().__call__(change, path) and not (set(p.parts) & IGNORED_DIRS)
                and not p.is_relative_to(DASHBOARD_DIR))


async def watch(root: Path, hub: Hub, stop: asyncio.Event) -> None:
    with contextlib.suppress(asyncio.CancelledError):
        async for changes in awatch(root, watch_filter=RepoFilter(), stop_event=stop, debounce=400):
            topics: set[str] = set()
            for _, path in changes:
                topics |= topics_for(root, Path(path))
            if topics:
                hub.publish(topics)
