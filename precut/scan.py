"""Find which models your code uses, and when they retire."""
from __future__ import annotations

import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from . import catalog

EXTS = {".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".go", ".rb", ".java", ".kt", ".rs", ".php",
        ".yaml", ".yml", ".json", ".toml", ".env", ".ini", ".cfg", ".sh", ".ipynb", ".md"}
SKIP_DIRS = {"node_modules", "venv", "env", "__pycache__", "dist", "build", "site-packages", "target",
             "anaconda3", "miniconda3", "Anaconda3", "Miniconda3", "envs", "pkgs", "AppData", "Library",
             "Applications", "Downloads", "Pictures", "Music", "Videos", "Movies"}
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Pipfile.lock",
             "composer.lock", "Cargo.lock", "uv.lock"}
MAX_FILES = 20_000


class TooBig(Exception):
    """The folder holds more than one project (e.g. a home folder)."""


def files(root: Path):
    """Code files under root, never entering dependency, environment or hidden folders."""
    if root.is_file():
        yield root
        return
    n = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and (not d.startswith(".") or d == ".github")
                       and not os.path.exists(os.path.join(dirpath, d, "pyvenv.cfg"))
                       and not os.path.exists(os.path.join(dirpath, d, "conda-meta"))]
        for f in filenames:
            if os.path.splitext(f)[1] in EXTS and f not in LOCKFILES:
                n += 1
                if n > MAX_FILES:
                    raise TooBig(root)
                yield Path(dirpath, f)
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
    if rootp.resolve() == Path.home().resolve() and os.environ.get("PRECUT_QUIET") != "1":
        print("Note: this is your home folder. Run precut inside a project folder for a faster scan.", file=sys.stderr)
    for p in files(rootp):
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
