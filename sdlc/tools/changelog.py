#!/usr/bin/env python3
"""Changelog fragments: one file per PR instead of edits to CHANGELOG.md (stdlib only).

  changelog.py new <ID> <slug> --type Added|Changed|Fixed|Removed|Security [--ids A,B] [--text "..."]
  changelog.py check --base <ref> [--head <ref>] [--branch <name>]    before the push of a pull request
  changelog.py assemble --version X.Y.Z [--ref <tag|sha>] [--date YYYY-MM-DD] [--only ID ...]   at release

A fragment is `changes/unreleased/<ID>-<slug>.md`:

    ---
    type: Added
    ids: TASK-270, UC-011
    ---
    - What changed, for a reader of the release notes (IDs in parentheses).

Why: every PR used to add lines under `## [Unreleased]` in CHANGELOG.md, so any two open PRs
conflicted. A new file per PR never conflicts. `assemble` moves the fragments into a dated
section of CHANGELOG.md and deletes them.

`check` rule (kept deliberately simple): a PR must ADD at least one fragment unless every changed
file is exempt. A fragment counts only when it is a direct child of changes/unreleased/ with a valid
name (anything else in that folder is rejected), and a pure rename of an existing fragment (same
content deleted and added) is not new. Exempt paths: docs/, tasks/, backlog/, context/, .sdlc/, changes/,
.codex/agents/ (generated copies of the agent prompts, like their exempt .md copies), and any `*.md`
file, so documentation-only and task-board-only PRs need no fragment. Exception: docs/legal/*.md is
served to users by GET /legal/{document}, so it is code. Bots (dependabot/, renovate/) are exempt.
Everything else counts as code, including sdlc/, .github/ and infra/.

`assemble` without --ref takes every fragment in the working tree (right only when the release is
cut from the tip of main). With --ref <tag|sha> it takes only the fragments that also exist in that
ref's tree, so fragments of features merged to main after the release was cut stay for the next one.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import TREE  # noqa: E402

FRAGMENT_DIR = "changes/unreleased"
FRAGMENT_TYPES = ("Added", "Changed", "Fixed", "Removed", "Security")
# Keep a Changelog order; Deprecated has no fragment type but may appear in older hand-written entries.
SECTION_ORDER = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
EXEMPT_PREFIXES = ("docs/", "tasks/", "backlog/", "context/", ".sdlc/", "changes/", ".codex/agents/")
LEGAL_RE = re.compile(r"^docs/legal/[^/]+\.md$")  # served by GET /legal/{document}: user-visible content
EXEMPT_BRANCH = re.compile(r"^(?:dependabot|renovate)/")
ID_RE = r"[A-Z][A-Z0-9]*-\d+"
NAME_RE = re.compile(rf"^{ID_RE}-[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
UNRELEASED = "## [Unreleased]"
NOTE = (
    "> New entries are not written here. Each PR adds a fragment file in `changes/unreleased/`\n"
    "> (`python sdlc/tools/changelog.py new`); `changelog.py assemble` moves the fragments into a\n"
    "> dated section at release."
)


class FragmentError(ValueError):
    pass


def parse_fragment(name: str, text: str) -> dict:
    """Return {name, type, ids, body}; raise FragmentError with a message naming the file."""
    if not NAME_RE.match(name):
        raise FragmentError(f"{name}: file name must be <ID>-<slug>.md (for example TASK-270-changelog-fragments.md)")
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        raise FragmentError(f"{name}: must start with a '---' front matter")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise FragmentError(f"{name}: front matter is not closed with '---'") from None
    meta: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise FragmentError(f"{name}: front matter line without ':' -> {line!r}")
        meta[key.strip().lower()] = value.strip()
    unknown = set(meta) - {"type", "ids"}
    if unknown:
        raise FragmentError(f"{name}: unknown front matter key(s): {', '.join(sorted(unknown))}")
    if meta.get("type") not in FRAGMENT_TYPES:
        raise FragmentError(f"{name}: type must be one of {', '.join(FRAGMENT_TYPES)}")
    ids = [i.strip() for i in meta.get("ids", "").split(",") if i.strip()]
    if not ids:
        raise FragmentError(f"{name}: ids is required (traceability), for example 'ids: TASK-270'")
    bad = [i for i in ids if not re.fullmatch(ID_RE, i)]
    if bad:
        raise FragmentError(f"{name}: invalid ID(s): {', '.join(bad)}")
    body = "\n".join(lines[end + 1:]).strip("\n")
    body = "\n".join(line.rstrip() for line in body.split("\n")).strip()
    if not body.startswith("- "):
        raise FragmentError(f"{name}: body must be Markdown bullets starting with '- '")
    return {"name": name, "type": meta["type"], "ids": ids, "body": body}


def load_fragments(root: Path) -> list[dict]:
    folder = root / FRAGMENT_DIR
    if not folder.is_dir():
        return []
    stray = [p.name + ("/" if p.is_dir() else "") for p in sorted(folder.iterdir())
             if p.is_dir() or p.suffix != ".md"]
    if stray:
        raise FragmentError(f"{FRAGMENT_DIR}/ holds only <ID>-<slug>.md files, found: {', '.join(stray)}")
    return [parse_fragment(p.name, p.read_text(encoding="utf-8"))
            for p in sorted(folder.glob("*.md"))]


def ref_fragment_names(ref: str) -> set[str]:
    """File names under changes/unreleased/ in the tree of `ref` (a tag or commit)."""
    out = subprocess.run(["git", "ls-tree", "-r", "--name-only", "-z", ref, "--", FRAGMENT_DIR + "/"],
                         cwd=TREE, capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        raise FragmentError(f"cannot read {ref!r}: {out.stderr.strip() or 'git ls-tree failed'}")
    prefix = FRAGMENT_DIR + "/"
    return {p[len(prefix):] for p in out.stdout.split("\0") if p.startswith(prefix)}


# ---- new -------------------------------------------------------------------------------------

def cmd_new(args: argparse.Namespace) -> int:
    if not re.fullmatch(ID_RE, args.id):
        print(f"changelog: invalid ID {args.id!r} (expected for example TASK-270 or UC-011)", file=sys.stderr)
        return 2
    if not SLUG_RE.match(args.slug):
        print(f"changelog: slug must be lowercase words joined by '-': {args.slug!r}", file=sys.stderr)
        return 2
    ids = [args.id] + [i.strip() for i in (args.ids or "").split(",") if i.strip() and i.strip() != args.id]
    text = args.text.strip() if args.text else "- Describe the change for a reader of the release notes."
    if not text.startswith("- "):
        text = "- " + text
    name = f"{args.id}-{args.slug}.md"
    path = TREE / FRAGMENT_DIR / name
    if path.exists():
        print(f"changelog: {path.relative_to(TREE).as_posix()} already exists", file=sys.stderr)
        return 1
    content = f"---\ntype: {args.type}\nids: {', '.join(ids)}\n---\n{text}\n"
    parse_fragment(name, content)  # fail before writing when the input is invalid
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    print(path.relative_to(TREE).as_posix())
    return 0


# ---- check -----------------------------------------------------------------------------------

def is_exempt(path: str) -> bool:
    if LEGAL_RE.match(path):
        return False
    return path.startswith(EXEMPT_PREFIXES) or path.endswith(".md")


def is_fragment_path(path: str) -> bool:
    parent, _, name = path.rpartition("/")
    return parent == FRAGMENT_DIR and bool(NAME_RE.match(name))


def changed_files(base: str, head: str) -> list[tuple[str, str, str]]:
    """(status, path, blob) of the PR: merge-base(base, head)..head, renames reported as delete + add.

    blob is the new blob for A and M and the old blob for D, so a pure rename can be recognised.
    """
    out = subprocess.run(["git", "diff", "--raw", "-z", "--no-renames", "--abbrev=40", f"{base}...{head}"],
                         cwd=TREE, capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "git diff failed")
    tokens = out.stdout.split("\0")
    result = []
    for i in range(0, len(tokens) - 1, 2):
        meta = tokens[i].lstrip(":").split()  # old mode, new mode, old sha, new sha, status
        if len(meta) < 5 or not tokens[i + 1]:
            continue
        status = meta[4][0]
        result.append((status, tokens[i + 1], meta[2] if status == "D" else meta[3]))
    return result


def evaluate(changes: list[tuple]) -> tuple[bool, list[str], list[str]]:
    """Return (ok, code_paths, added_fragments) for a list of (status, path[, blob])."""
    deleted_blobs = {c[2] for c in changes if c[0] == "D" and len(c) > 2 and is_fragment_path(c[1])}
    added = [c[1] for c in changes
             if c[0] == "A" and is_fragment_path(c[1]) and not (len(c) > 2 and c[2] in deleted_blobs)]
    code = [c[1] for c in changes if not is_exempt(c[1])]
    return (not code or bool(added)), code, added


def cmd_check(args: argparse.Namespace) -> int:
    try:
        fragments = load_fragments(TREE)
    except FragmentError as e:
        print(f"changelog: {e}", file=sys.stderr)
        return 1
    if args.branch and EXEMPT_BRANCH.match(args.branch):
        print(f"changelog: branch {args.branch} is exempt (bot)")
        return 0
    try:
        changes = changed_files(args.base, args.head)
    except RuntimeError as e:
        print(f"changelog: cannot list the changed files: {e}", file=sys.stderr)
        return 2
    ok, code, added = evaluate(changes)
    if ok:
        what = f"{len(added)} new fragment(s)" if added else "no code paths changed"
        print(f"changelog: ok ({what}; {len(fragments)} fragment(s) valid)")
        return 0
    shown = ", ".join(code[:5]) + (f", ... (+{len(code) - 5})" if len(code) > 5 else "")
    print("changelog: this PR changes code but adds no fragment in changes/unreleased/.\n"
          f"  code paths: {shown}\n"
          "  add one: python sdlc/tools/changelog.py new <ID> <slug> --type Added|Changed|Fixed|Removed|Security\n"
          "  (PRs that change only docs/, tasks/, backlog/, context/, .sdlc/ or *.md files are exempt, "
          "except docs/legal/*.md; renaming another PR's fragment is not a new fragment)",
          file=sys.stderr)
    return 1


# ---- assemble --------------------------------------------------------------------------------

def split_unreleased(text: str) -> tuple[str, str, str]:
    """Return (before, unreleased_body, after): CHANGELOG split around the [Unreleased] section."""
    lines = text.split("\n")
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == UNRELEASED)
    except StopIteration:
        raise FragmentError(f"CHANGELOG.md has no '{UNRELEASED}' heading") from None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[:start]), "\n".join(lines[start + 1:end]), "\n".join(lines[end:])


def legacy_sections(body: str) -> dict[str, str]:
    """Hand-written entries still under [Unreleased]: {type: text}. The fragment note is dropped."""
    sections: dict[str, list[str]] = {}
    current = None
    for line in body.split("\n"):
        if line.startswith("### "):
            current = line[4:].strip()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return {k: "\n".join(v).strip("\n") for k, v in sections.items() if "\n".join(v).strip()}


def build_section(version: str, date: str, groups: dict[str, list[str]]) -> str:
    out = [f"## [{version}] - {date}", ""]
    order = list(SECTION_ORDER) + sorted(set(groups) - set(SECTION_ORDER))
    for kind in order:
        chunks = [c for c in groups.get(kind, []) if c.strip()]
        if chunks:
            out += [f"### {kind}", "", "\n".join(chunks), ""]
    return "\n".join(out)


def cmd_assemble(args: argparse.Namespace) -> int:
    if not VERSION_RE.match(args.version):
        print(f"changelog: version must be X.Y.Z: {args.version!r}", file=sys.stderr)
        return 2
    date = args.date or dt.date.today().isoformat()
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise ValueError(date)
        dt.date.fromisoformat(date)
    except ValueError:
        print(f"changelog: date must be a real date YYYY-MM-DD: {date!r}", file=sys.stderr)
        return 2
    path = TREE / "CHANGELOG.md"
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if re.search(rf"^## \[{re.escape(args.version)}\]", text, re.M):
        print(f"changelog: CHANGELOG.md already has a section for {args.version}", file=sys.stderr)
        return 1
    try:
        fragments = load_fragments(TREE)
        before, body, after = split_unreleased(text)
        if args.ref:
            in_ref = ref_fragment_names(args.ref)
            fragments = [f for f in fragments if f["name"] in in_ref]
    except FragmentError as e:
        print(f"changelog: {e}", file=sys.stderr)
        return 1
    if args.only:
        wanted = tuple(f"{i}-" for i in args.only)
        fragments = [f for f in fragments if f["name"].startswith(wanted)]
    legacy = {} if args.only else legacy_sections(body)
    if not fragments and not legacy:
        where = f" that are also in {args.ref}" if args.ref else ""
        print(f"changelog: nothing to assemble (no fragments in changes/unreleased/{where})", file=sys.stderr)
        return 1
    groups: dict[str, list[str]] = {}
    for f in fragments:
        groups.setdefault(f["type"], []).append(f["body"])
    for kind, chunk in legacy.items():
        groups.setdefault(kind, []).append(chunk)
    section = build_section(args.version, date, groups)
    kept = body if args.only else None
    unreleased = [UNRELEASED, ""]
    unreleased += kept.strip("\n").split("\n") if kept is not None and kept.strip() else NOTE.split("\n")
    result = before.rstrip("\n") + "\n\n" + "\n".join(unreleased).rstrip("\n") + "\n\n" + section.rstrip("\n") + "\n"
    if after.strip():
        result += "\n" + after.lstrip("\n")
    path.write_text(result, encoding="utf-8", newline="\n")
    for f in fragments:
        (TREE / FRAGMENT_DIR / f["name"]).unlink()
    print(f"changelog: assembled {len(fragments)} fragment(s)"
          f"{' and the hand-written [Unreleased] entries' if legacy else ''} into [{args.version}]")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new", help="create a fragment")
    n.add_argument("id", help="primary ID of the PR, for example TASK-270 or UC-011")
    n.add_argument("slug", help="lowercase words joined by '-'")
    n.add_argument("--type", required=True, choices=FRAGMENT_TYPES)
    n.add_argument("--ids", help="more IDs, comma separated")
    n.add_argument("--text", help="the bullet text (a placeholder is written when omitted)")
    c = sub.add_parser("check", help="CI: a PR with code changes adds a fragment")
    c.add_argument("--base", required=True, help="base commit or ref of the PR")
    c.add_argument("--head", default="HEAD")
    c.add_argument("--branch", help="PR branch name (bot branches are exempt)")
    a = sub.add_parser("assemble", help="move the fragments into a dated CHANGELOG.md section")
    a.add_argument("--version", required=True)
    a.add_argument("--date")
    a.add_argument("--ref", metavar="TAG_OR_SHA",
                   help="assemble only the fragments that exist in this ref's tree (the release tag), "
                        "so fragments merged to main after the cut stay for the next release")
    a.add_argument("--only", action="append", metavar="ID",
                   help="assemble only fragments of this ID (repeatable), for a patch release; "
                        "the hand-written [Unreleased] entries stay")
    args = p.parse_args(argv)
    return {"new": cmd_new, "check": cmd_check, "assemble": cmd_assemble}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
