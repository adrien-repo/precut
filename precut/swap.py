"""Rewrite a model name across your code: show the diff, or apply it."""
from __future__ import annotations

import difflib
import re
from pathlib import Path

from .scan import scan


def plan(root: str, old: str, new: str) -> dict[str, tuple[str, str]]:
    """{file: (before, after)} for every file that names `old` (exact string, quoted)."""
    files = {h.file for h in scan(root) if h.written == old}
    pat = re.compile(r"""(["'`])""" + re.escape(old) + r"""\1""")
    out = {}
    for f in sorted(files):
        before = Path(f).read_text(encoding="utf-8")
        after = pat.sub(lambda m: m.group(1) + new + m.group(1), before)
        if after != before:
            out[f] = (before, after)
    return out


def diff(changes: dict) -> str:
    return "".join("".join(difflib.unified_diff(b.splitlines(True), a.splitlines(True), f"a/{f}", f"b/{f}"))
                   for f, (b, a) in changes.items())


def apply(changes: dict) -> list[str]:
    for f, (_, after) in changes.items():
        Path(f).write_text(after, encoding="utf-8")
    return list(changes)
