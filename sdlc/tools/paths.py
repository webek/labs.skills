"""Repository paths shared by the factory tools (stdlib only).

TREE is the checkout the tool runs in (a linked git worktree for a parallel subagent).
STATE_ROOT is the main checkout: project runtime state (.sdlc/) and the context inbox live
there once, so subagents working in worktrees report to the same state the dashboard reads.
"""
from __future__ import annotations

from pathlib import Path

TREE = Path(__file__).resolve().parents[2]


def main_worktree(tree: Path = TREE) -> Path:
    """Main checkout of a linked worktree (`.git` is a file pointing at .git/worktrees/<name>)."""
    dot_git = tree / ".git"
    if not dot_git.is_file():
        return tree
    try:
        line = dot_git.read_text(encoding="utf-8").strip()
        if not line.startswith("gitdir:"):
            return tree
        gitdir = (tree / line.split(":", 1)[1].strip()).resolve()
        commondir_file = gitdir / "commondir"
        common = (gitdir / commondir_file.read_text(encoding="utf-8").strip()).resolve() \
            if commondir_file.exists() else gitdir.parents[1]
        return common.parent if common.name == ".git" else tree
    except (OSError, IndexError):
        return tree


STATE_ROOT = main_worktree()
SDLC_DIR = STATE_ROOT / ".sdlc"
