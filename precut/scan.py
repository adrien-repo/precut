"""Find which models your code uses, and when they retire."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from . import catalog

EXTS = {".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".go", ".rb", ".java", ".kt", ".rs", ".php",
        ".yaml", ".yml", ".json", ".toml", ".env", ".ini", ".cfg", ".sh", ".ipynb", ".md"}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".precut", "site-packages"}
QUOTED = re.compile(r"""["'`]([A-Za-z0-9][A-Za-z0-9._:/@\-]{2,120})["'`]""")
BARE = re.compile(r"""(?:model|MODEL|model_name|deployment)\s*[=:]\s*([A-Za-z0-9][A-Za-z0-9._:/@\-]{2,120})""")


@dataclass
class Hit:
    model: catalog.Model
    written: str          # the string as it appears in the file
    file: str
    line: int


def _looks_like_model(s: str) -> bool:
    return bool(re.search(r"\d", s)) and not s.startswith(("http", "/", "./")) and " " not in s


def scan(root: str = ".", max_bytes: int = 2_000_000) -> list[Hit]:
    """Every string in the code that names a model in the catalog."""
    hits, cache = [], {}
    rootp = Path(root)
    files = [rootp] if rootp.is_file() else [
        p for p in rootp.rglob("*") if p.is_file() and p.suffix in EXTS
        and not any(part in SKIP_DIRS for part in p.parts)]
    for p in files:
        try:
            if p.stat().st_size > max_bytes:
                continue
            lines = p.read_text(errors="ignore").splitlines()
        except OSError:
            continue
        for n, line in enumerate(lines, 1):
            for m in list(QUOTED.finditer(line)) + list(BARE.finditer(line)):
                s = m.group(1)
                if not _looks_like_model(s):
                    continue
                if s not in cache:
                    cache[s] = catalog.find(s)
                if cache[s]:
                    hits.append(Hit(cache[s], s, str(p), n))
    # one hit per (file, line, string)
    seen, out = set(), []
    for h in hits:
        k = (h.file, h.line, h.written)
        if k not in seen:
            seen.add(k)
            out.append(h)
    return out


def status(hits: list[Hit]) -> list[dict]:
    """One row per model used: where, when it retires, its official successor."""
    by = defaultdict(list)
    for h in hits:
        by[h.model.id].append(h)
    rows = []
    for mid, hs in by.items():
        m = hs[0].model
        s = catalog.successor_of(m)
        date, _, src = catalog.retirement(m)
        days = None
        if date:
            import datetime as _dt
            days = (_dt.date.fromisoformat(date[:10]) - _dt.date.today()).days
        rows.append(dict(
            model=hs[0].written, catalog_id=m.id, host=catalog.maker_host(hs[0].written) or m.host,
            retires=date, days_left=days,
            date_source=src if src != m.host else None,
            successor=s.id if s else None,
            price_change=(f"{((s.input * 3 + s.output) / (m.input * 3 + m.output) - 1) * 100:+.0f}%"
                          if s and (m.input * 3 + m.output) > 0 else None),
            uses=len(hs), where=", ".join(sorted({f"{Path(h.file).name}:{h.line}" for h in hs})[:4]),
        ))
    rows.sort(key=lambda r: (r["days_left"] is None, r["days_left"] if r["days_left"] is not None else 0))
    return rows
