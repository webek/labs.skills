#!/usr/bin/env python3
"""Strict YAML subset parser for task specs (stdlib only).

  load(text)   PyYAML's safe_load when PyYAML is installed, otherwise parse(text)
  parse(text)  the subset below; anything else raises YAMLError with the line number

Supported: block mappings, block sequences (of scalars, mappings, or nested blocks), plain, single- and
double-quoted scalars, integers, floats, true/false, null/~, flow lists of scalars (`[a, "b, c"]`), empty
`[]` and `{}`, literal `|` and folded `>` block scalars with chomping (`|-`, `|+`, `>-`) and an optional
indentation digit, and `#` comments. Not supported (error): anchors, aliases, tags, flow mappings with
content, nested flow lists, `?` keys, multi-line plain scalars, several documents, tabs in indentation.
"""
from __future__ import annotations

import re

__all__ = ["YAMLError", "load", "parse", "dump"]


class YAMLError(ValueError):
    def __init__(self, message: str, line: int | None = None) -> None:
        self.line = line
        super().__init__(f"line {line}: {message}" if line else message)


KEY = re.compile(r"""^(?P<key>"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^\s#'"\[\]{},&*!|>%@`?-][^#]*?|-[^\s#][^#]*?)\s*:(?:\s+|$)(?P<rest>.*)$""")
INT = re.compile(r"^[-+]?(?:0|[1-9]\d*)$")
FLOAT = re.compile(r"^[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?$")
BLOCK = re.compile(r"^(?P<style>[|>])(?P<a>[-+1-9]?)(?P<b>[-+1-9]?)\s*(?:#.*)?$")
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/", "0": "\0", " ": " ", "e": "\x1b"}


def strip_comment(text: str) -> str:
    """Plain text without a trailing ` # comment` (a `#` only starts a comment after whitespace)."""
    m = re.search(r"(^|\s)#", text)
    return (text[:m.start()] if m else text).rstrip()


def _double(body: str, line: int) -> str:
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        nxt = body[i + 1:i + 2]
        if nxt in ESCAPES:
            out.append(ESCAPES[nxt])
            i += 2
        elif nxt in ("x", "u", "U"):
            size = {"x": 2, "u": 4, "U": 8}[nxt]
            digits = body[i + 2:i + 2 + size]
            if not re.fullmatch(rf"[0-9a-fA-F]{{{size}}}", digits):
                raise YAMLError(f"bad escape \\{nxt}{digits}", line)
            out.append(chr(int(digits, 16)))
            i += 2 + size
        else:
            raise YAMLError(f"unsupported escape \\{nxt}", line)
    return "".join(out)


def _quoted(text: str, line: int) -> tuple[str, str]:
    """(value, rest after the closing quote) of a quoted scalar at the start of text."""
    q = text[0]
    i = 1
    while i < len(text):
        if q == '"' and text[i] == "\\":
            i += 2
            continue
        if text[i] == q:
            if q == "'" and text[i + 1:i + 2] == "'":
                i += 2
                continue
            body = text[1:i]
            value = _double(body, line) if q == '"' else body.replace("''", "'")
            return value, text[i + 1:]
        i += 1
    raise YAMLError("unterminated quoted scalar (multi-line quoted scalars are not supported)", line)


def _plain(text: str, line: int):
    if text in ("", "~", "null", "Null", "NULL"):
        return None
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if INT.match(text):
        return int(text)
    if FLOAT.match(text) and any(ch in text for ch in ".eE"):
        return float(text)
    if text[0] in "&*!%@`":
        raise YAMLError(f"unsupported YAML feature (anchor, alias, tag, or reserved indicator): {text[:30]!r}", line)
    if text[0] in "{":
        raise YAMLError("flow mappings are not supported; use a block mapping", line)
    if text[0] in "]}," or text.startswith(("? ", "- ")):
        raise YAMLError(f"unexpected {text[0]!r}", line)
    if ": " in text or text.endswith(":"):
        raise YAMLError(f"plain scalar contains ': '; quote it: {text[:40]!r}", line)
    return text


def _flow_list(text: str, line: int) -> tuple[list, str]:
    items: list = []
    i = 1
    expect_item = True
    while True:
        while i < len(text) and text[i] == " ":
            i += 1
        if i >= len(text):
            raise YAMLError("unterminated flow list (flow lists must stay on one line)", line)
        c = text[i]
        if c == "]":
            return items, text[i + 1:]
        if c == ",":
            if expect_item:
                raise YAMLError("empty item in flow list", line)
            expect_item = True
            i += 1
            continue
        if not expect_item:
            raise YAMLError("missing ',' in flow list", line)
        if c in "[{":
            raise YAMLError("nested flow collections are not supported", line)
        if c in "\"'":
            value, rest = _quoted(text[i:], line)
            items.append(value)
            i = len(text) - len(rest)
        else:
            j = i
            while j < len(text) and text[j] not in ",]":
                j += 1
            raw = text[i:j].strip()
            if " #" in raw:
                raise YAMLError("comment inside a flow list", line)
            items.append(_plain(raw, line))
            i = j
        expect_item = False


def scalar(text: str, line: int):
    """Value of an inline scalar or flow list (text has no leading whitespace)."""
    if not text or text.startswith("#"):
        return None
    if text[0] in "\"'":
        value, rest = _quoted(text, line)
    elif text[0] == "[":
        value, rest = _flow_list(text, line)
    elif text.startswith("{}"):
        value, rest = {}, text[2:]
    else:
        return _plain(strip_comment(text), line)
    rest = rest.strip()
    if rest and not rest.startswith("#"):
        raise YAMLError(f"unexpected text after value: {rest[:30]!r}", line)
    return value


class _Parser:
    def __init__(self, text: str) -> None:
        self.lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if self.lines and self.lines[0].startswith("\ufeff"):
            self.lines[0] = self.lines[0][1:]
        self.i = 0
        self.override: dict[int, tuple[int, str]] = {}  # line index -> (indent, content) of a `- key: v` item

    def peek(self) -> tuple[int, int, str] | None:
        """(index, indent, content) of the next line with content, skipping blanks and comments."""
        while self.i < len(self.lines):
            if self.i in self.override:
                indent, content = self.override[self.i]
                return self.i, indent, content
            raw = self.lines[self.i]
            stripped = raw.lstrip(" ")
            if stripped.startswith("\t") or (not stripped.strip() == "" and "\t" in raw[:len(raw) - len(stripped)]):
                raise YAMLError("tab in indentation; use spaces", self.i + 1)
            if not stripped.strip() or stripped.startswith("#"):
                self.i += 1
                continue
            if raw.startswith(("---", "...")) and raw[:3] in ("---", "...") and (len(raw) == 3 or raw[3] in " \t"):
                if self.i == 0 or all(not l.strip() or l.lstrip().startswith("#") for l in self.lines[:self.i]):
                    if raw[3:].strip() and not raw[3:].strip().startswith("#"):
                        raise YAMLError("content after '---' is not supported", self.i + 1)
                    self.i += 1
                    continue
                raise YAMLError("several YAML documents are not supported", self.i + 1)
            return self.i, len(raw) - len(stripped), stripped.rstrip()
        return None

    def document(self):
        first = self.peek()
        if first is None:
            return None
        _, indent, _ = first
        value = self.block(indent)
        rest = self.peek()
        if rest is not None:
            raise YAMLError("unexpected indentation or text after the document", rest[0] + 1)
        return value

    def block(self, indent: int):
        at = self.peek()
        assert at is not None
        idx, ind, content = at
        if ind != indent:
            raise YAMLError("bad indentation", idx + 1)
        if content == "-" or content.startswith("- "):
            return self.sequence(indent)
        if KEY.match(content):
            return self.mapping(indent)
        if content.startswith("? "):
            raise YAMLError("complex keys ('? ') are not supported", idx + 1)
        self.i = idx + 1
        self.override.pop(idx, None)
        value = scalar(content, idx + 1)
        nxt = self.peek()
        if nxt is not None and nxt[1] > indent:
            raise YAMLError("multi-line plain scalars are not supported; use '|' or '>'", nxt[0] + 1)
        return value

    def value_after(self, rest: str, idx: int, indent: int, in_sequence: bool = False):
        """Value of a key (or `- ` item) whose inline text is rest; indent is the key's or dash's column."""
        rest = rest.strip()
        m = BLOCK.match(rest)
        if m:
            return self.block_scalar(m, idx, indent)
        if rest and not rest.startswith("#"):
            value = scalar(rest, idx + 1)
            nxt = self.peek()
            if nxt is not None and nxt[1] > indent:
                raise YAMLError("multi-line plain scalars are not supported; use '|' or '>'", nxt[0] + 1)
            return value
        nxt = self.peek()
        if nxt is None:
            return None
        n_idx, n_ind, n_content = nxt
        if n_ind > indent:
            return self.block(n_ind)
        if not in_sequence and n_ind == indent and (n_content == "-" or n_content.startswith("- ")):
            return self.sequence(indent)  # `key:` followed by `- item` at the same column
        return None

    def mapping(self, indent: int) -> dict:
        out: dict = {}
        while True:
            at = self.peek()
            if at is None or at[1] < indent:
                return out
            idx, ind, content = at
            if ind > indent:
                raise YAMLError("bad indentation", idx + 1)
            if content == "-" or content.startswith("- "):
                if out:
                    raise YAMLError("sequence item where a mapping key was expected", idx + 1)
            if content.startswith("? "):
                raise YAMLError("complex keys ('? ') are not supported", idx + 1)
            m = KEY.match(content)
            if not m:
                raise YAMLError(f"expected 'key: value', got {content[:40]!r}", idx + 1)
            raw_key = m["key"].strip()
            key = _quoted(raw_key, idx + 1)[0] if raw_key[0] in "\"'" else raw_key
            if raw_key[0] not in "\"'" and key.startswith(("&", "*", "!")):
                raise YAMLError("anchors, aliases and tags are not supported", idx + 1)
            if key in out:
                raise YAMLError(f"duplicate key {key!r}", idx + 1)
            self.i = idx + 1
            self.override.pop(idx, None)
            out[key] = self.value_after(m["rest"], idx, indent)

    def sequence(self, indent: int) -> list:
        out: list = []
        while True:
            at = self.peek()
            if at is None or at[1] < indent:
                return out
            idx, ind, content = at
            if ind > indent:
                raise YAMLError("bad indentation", idx + 1)
            if not (content == "-" or content.startswith("- ")):
                return out
            rest = content[1:]
            inner = rest.lstrip(" ")
            col = indent + 1 + (len(rest) - len(inner))
            self.override.pop(idx, None)
            if inner and (KEY.match(inner) or inner == "-" or inner.startswith("- ")):
                self.override[idx] = (col, inner)  # `- key: v`: the item is a mapping starting on this line
                out.append(self.block(col))
                continue
            self.i = idx + 1
            out.append(self.value_after(inner, idx, indent, in_sequence=True))

    def block_scalar(self, m: re.Match, idx: int, indent: int) -> str:
        flags = m["a"] + m["b"]
        chomp = "-" if "-" in flags else "+" if "+" in flags else ""
        digit = next((int(c) for c in flags if c.isdigit()), None)
        self.i = idx + 1
        body: list[str] = []
        content_indent = indent + digit if digit else None
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if not raw.strip():
                body.append("")
                self.i += 1
                continue
            lead = len(raw) - len(raw.lstrip(" "))
            if raw[lead:lead + 1] == "\t" and content_indent is None:
                raise YAMLError("tab in indentation; use spaces", self.i + 1)
            if content_indent is None:
                if lead <= indent:
                    break
                content_indent = lead
            if lead < content_indent:
                if lead > indent:
                    raise YAMLError("block scalar line is less indented than its first line", self.i + 1)
                break
            body.append(raw[content_indent:])
            self.i += 1
        trailing = 0
        while body and body[-1] == "":
            body.pop()
            trailing += 1
        if m["style"] == "|":
            text = "\n".join(body)
        else:
            text, prev, blanks = "", None, 0
            for line in body:
                if line == "":
                    blanks += 1
                    continue
                more = line[0] in " \t"  # more-indented lines keep their line breaks
                if prev is None:
                    text += "\n" * blanks
                elif prev == "normal" and not more:
                    text += "\n" * blanks if blanks else " "
                else:
                    text += "\n" * (blanks + 1)
                text += line
                prev, blanks = ("more" if more else "normal"), 0
        if not body:
            return "\n" * trailing if chomp == "+" else ""
        if chomp == "-":
            return text
        if chomp == "+":
            return text + "\n" + "\n" * trailing
        return text + "\n"


def parse(text: str):
    """Parse the supported YAML subset; raises YAMLError (a ValueError) with a line number."""
    return _Parser(text).document()


def load(text: str):
    try:
        import yaml  # type: ignore[import-not-found]  # noqa: PLC0415
    except ImportError:
        return parse(text)
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as e:  # type: ignore[attr-defined]
        mark = getattr(e, "problem_mark", None)
        raise YAMLError(str(getattr(e, "problem", None) or e), mark.line + 1 if mark else None) from e


def _dump_scalar(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if text == "" or text != text.strip() or re.search(r"[:#\[\]{},&*!|>'\"%@`]|^[-?]", text) \
            or _safe_plain(text) is not text:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def _safe_plain(text: str):
    try:
        value = _plain(text, 0)
    except YAMLError:
        return None
    return text if value == text else None


def dump(value, indent: int = 0) -> str:
    """Block YAML for dicts, lists, and scalars (multi-line strings as `|` blocks); parse(dump(x)) == x."""
    pad = " " * indent
    if isinstance(value, dict):
        if not value:
            return pad + "{}\n"
        out = []
        for k, v in value.items():
            key = _dump_scalar(str(k))
            if isinstance(v, (dict, list)) and v:
                out.append(f"{pad}{key}:\n{dump(v, indent + 2)}")
            elif isinstance(v, str) and "\n" in v:
                out.append(f"{pad}{key}: {_block(v, indent + 2)}")
            else:
                out.append(f"{pad}{key}: {_dump_scalar(v) if not isinstance(v, (dict, list)) else '[]' if isinstance(v, list) else '{}'}\n")
        return "".join(out)
    if isinstance(value, list):
        if not value:
            return pad + "[]\n"
        out = []
        for item in value:
            if isinstance(item, dict) and item:
                inner = dump(item, indent + 2)
                out.append(pad + "- " + inner[indent + 2:])
            elif isinstance(item, list) and item:
                out.append(f"{pad}-\n{dump(item, indent + 2)}")
            elif isinstance(item, str) and "\n" in item:
                out.append(f"{pad}- {_block(item, indent + 2)}")
            else:
                out.append(f"{pad}- {_dump_scalar(item)}\n")
        return "".join(out)
    return pad + _dump_scalar(value) + "\n"


def _block(text: str, indent: int) -> str:
    chomp = "" if text.endswith("\n") and not text.endswith("\n\n") else "-" if not text.endswith("\n") else "+"
    lines = text[:-1].split("\n") if text.endswith("\n") and chomp == "" else text.rstrip("\n").split("\n") \
        if chomp == "+" else text.split("\n")
    pad = " " * indent
    body = "".join((pad + line if line else "") + "\n" for line in lines)
    if chomp == "+":
        body += "\n" * (len(text) - len(text.rstrip("\n")) - 1)
    return f"|{chomp}\n{body}"
