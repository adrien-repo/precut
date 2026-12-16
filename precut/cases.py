"""Load the rehearsal set: recorded calls, or your own logs (JSONL / CSV)."""
from __future__ import annotations

import csv
import hashlib
import json
import random
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Case:
    id: str
    request: dict            # messages (+ system, max_tokens, ...)
    output: str              # the answer you have today (baseline)
    model: str | None = None
    host: str | None = None
    out_tokens: int | None = None
    ts: float | None = None
    meta: dict = field(default_factory=dict)


def _mk(request: dict, output: str, **kw) -> Case:
    key = json.dumps(request, sort_keys=True, ensure_ascii=False)
    return Case(hashlib.sha1(key.encode()).hexdigest()[:10], request, output or "", **kw)


def load(path: str = ".precut/recordings.jsonl", model: str | None = None,
         limit: int | None = None, seed: int = 7, approved_only: bool = False) -> list[Case]:
    """Accepts:
      * recordings from `import precut.record`
      * JSONL with {"messages": [...], "output": "..."} or {"prompt"/"input": "...", "output": "..."}
      * CSV with columns prompt (or input) and output
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"{path} not found: record calls with `import precut.record`, "
                                "or pass a JSONL/CSV of prompts and outputs")
    cases = []
    if p.suffix.lower() == ".csv":
        with p.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                prompt = row.get("prompt") or row.get("input") or ""
                cases.append(_mk({"messages": [{"role": "user", "content": prompt}]}, row.get("output", "")))
    else:
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            req = d.get("request") or ({"messages": d["messages"]} if "messages" in d else
                                       {"messages": [{"role": "user", "content": d.get("prompt") or d.get("input") or ""}]})
            usage = d.get("usage") or {}
            if approved_only and not d.get("approved"):
                continue
            c = _mk(req, d.get("output", ""), model=d.get("model"), host=d.get("host"),
                    out_tokens=usage.get("output"), ts=d.get("ts"),
                    meta={"tokens_in": usage.get("input"), "task": d.get("task") or d.get("category")})
            if d.get("id"):
                c.id = d["id"]
            cases.append(c)
    if model:
        cases = [c for c in cases if c.model is None or c.model == model]
    # identical requests: keep one
    uniq = list({c.id: c for c in cases}.values())
    if limit and len(uniq) > limit:
        random.Random(seed).shuffle(uniq)
        uniq = uniq[:limit]
    return uniq


def models_in(path: str = ".precut/recordings.jsonl") -> dict[str, int]:
    counts = {}
    p = Path(path)
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                m = json.loads(line).get("model")
            except ValueError:
                continue
            if m:
                counts[m] = counts.get(m, 0) + 1
    return counts


def daily_volume(cases: list[Case]) -> float | None:
    """Calls per day, from recording timestamps (None if unknown)."""
    ts = sorted(c.ts for c in cases if c.ts)
    if len(ts) < 2 or ts[-1] - ts[0] < 3600:
        return None
    return len(ts) / ((ts[-1] - ts[0]) / 86400)
