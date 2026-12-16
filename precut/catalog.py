"""Model catalog: prices, retirement dates and official successors.

Source: LiteLLM's public price file (community-maintained), which lists, per model and host,
prices, `deprecation_date` and `successor_model`. Downloaded once a day and cached.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PRICES_URL = ("https://raw.githubusercontent.com/BerriAI/litellm/main/"
              "model_prices_and_context_window.json")
CACHE = Path(os.environ.get("PRECUT_CACHE", Path.home() / ".cache" / "precut"))


@dataclass(frozen=True)
class Model:
    id: str                 # catalog id, e.g. "nebius/meta-llama/Llama-3.3-70B-Instruct"
    name: str               # canonical name, e.g. "llama-3.3-70b"
    host: str               # provider key
    input: float            # $ per input token
    output: float           # $ per output token
    retires: str | None     # ISO date
    successor: str | None   # catalog id of the official successor

    @property
    def api_id(self) -> str:
        """The id to send to the host's API."""
        for prefix in (self.host + "/", "openrouter/"):
            if self.id.startswith(prefix):
                return self.id[len(prefix):]
        return self.id

    def days_left(self, today: dt.date | None = None) -> int | None:
        if not self.retires:
            return None
        today = today or dt.date.today()
        try:
            return (dt.date.fromisoformat(self.retires[:10]) - today).days
        except ValueError:
            return None


_STRIP = re.compile(r"(-instruct|-turbo|-fp8.*|-maas|-versatile|-latest|:free|-chat|-spot|-flex|-hf)$")


def canonical(raw: str) -> str:
    n = raw.split("/")[-1].lower()
    n = re.sub(r"^(meta-(?=llama)|meta\.|anthropic\.|@cf-)", "", n)
    n = re.sub(r"v(\d+)p(\d+)", r"\1.\2", n)
    for _ in range(4):
        n = _STRIP.sub("", n)
    for _ in range(2):
        n = re.sub(r"-\d{8}$|-\d{4}-\d{2}-\d{2}$|@.*$|-v\d+:\d+$", "", n)
    return n


def _fetch(refresh: bool) -> Path | None:
    local = os.environ.get("PRECUT_PRICES")
    if local:
        return Path(local)
    path = CACHE / "litellm.json"
    fresh = path.exists() and time.time() - path.stat().st_mtime < 86400
    if fresh and not refresh:
        return path
    if os.environ.get("PRECUT_OFFLINE") == "1":
        return path if path.exists() else None
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        if os.environ.get("PRECUT_QUIET") != "1":
            import sys
            print("Downloading the model catalog (about 6 MB, once a day)...", file=sys.stderr)
        with urllib.request.urlopen(PRICES_URL, timeout=20) as r:
            path.write_bytes(r.read())
    except Exception:
        pass
    return path if path.exists() else None


@lru_cache(maxsize=1)
def load(refresh: bool = False) -> dict[str, Model]:
    path = _fetch(refresh)
    if not path:
        raise RuntimeError("No model catalog: could not download it and no cached copy. "
                           "Set PRECUT_PRICES to a local copy of model_prices_and_context_window.json.")
    raw = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for mid, v in raw.items():
        if not isinstance(v, dict) or v.get("mode") != "chat":
            continue
        i, o = v.get("input_cost_per_token"), v.get("output_cost_per_token")
        if i is None or o is None:
            continue
        out[mid] = Model(mid, canonical(mid), v.get("litellm_provider", "?"), float(i), float(o),
                         v.get("deprecation_date"), v.get("successor_model"))
    return out


@lru_cache(maxsize=1)
def _index() -> tuple[dict, dict]:
    by_name, by_api = {}, {}
    for m in load().values():
        by_name.setdefault(m.name, []).append(m)
        by_api.setdefault(m.api_id, []).append(m)
    return by_name, by_api


def find(name: str, host: str | None = None) -> Model | None:
    """Resolve a model string as written in code ('gpt-4o', 'nebius/Qwen/...', 'claude-3-5-haiku-20241022')."""
    cat = load()
    if name in cat:
        return cat[name]
    if host and f"{host}/{name}" in cat:
        return cat[f"{host}/{name}"]
    by_name, by_api = _index()
    hits = list({id(m): m for m in by_name.get(canonical(name), []) + by_api.get(name, [])}.values())
    if host:
        hits = [m for m in hits if m.host == host] or hits
    if not hits:
        return None
    labs = ["openai", "anthropic", "gemini", "mistral", "xai", "deepseek"]
    hits.sort(key=lambda m: (m.host not in labs, labs.index(m.host) if m.host in labs else 0, m.input))
    return hits[0]


MAKERS = [(r"^claude", "anthropic"), (r"^(gpt|o\d|chatgpt|text-embedding|davinci)", "openai"), (r"^gemini", "gemini"),
          (r"^(mistral|mixtral|ministral|codestral|magistral|devstral|pixtral)", "mistral"), (r"^grok", "xai"),
          (r"^deepseek", "deepseek")]


def maker_host(written: str) -> str | None:
    """The maker's own API for a bare model name ('claude-…' -> anthropic), None if unknown or prefixed."""
    if "/" in written or "@" in written or written.startswith(("anthropic.", "us.", "eu.", "global.")):
        return None
    s = written.lower()
    return next((h for pat, h in MAKERS if re.match(pat, s)), None)


def retirement(m: Model) -> tuple[str | None, str | None, str | None]:
    """(date, successor id, host it was announced for), looking across every host's listing.

    Labs drop a model from their own price list once it retires, while clouds that resell it
    (Bedrock, Azure, Vertex...) often still list its date. So the earliest date across listings wins.
    """
    if m.retires:
        return m.retires, m.successor, m.host
    same = [x for x in load().values() if x.name == m.name and x.retires]
    if not same:
        return None, None, None
    x = min(same, key=lambda x: x.retires)
    return x.retires, x.successor, x.host


def successor_of(m: Model) -> Model | None:
    date, succ, host = retirement(m)
    if not succ:
        return None
    cat = load()
    s = cat.get(succ) or find(succ, m.host) or find(canonical(succ))
    labs = ("openai", "anthropic", "gemini", "mistral", "xai", "deepseek")
    if s and s.host not in labs:           # prefer the maker's own listing of the successor
        own = [x for x in cat.values() if x.name == s.name and x.host in labs]
        if own:
            s = min(own, key=lambda x: x.input)
    seen = {m.id}
    # follow chains (a successor that itself retires before you could use it)
    while s and s.successor and s.id not in seen and (s.days_left() or 1) <= 0:
        seen.add(s.id)
        s = cat.get(s.successor) or find(s.successor, s.host)
    return s


def upcoming(days: int = 90, hosts=None, today: dt.date | None = None) -> list[Model]:
    rows = []
    for m in load().values():
        d = m.days_left(today)
        if d is not None and 0 <= d <= days and (not hosts or m.host in hosts):
            rows.append(m)
    return sorted(rows, key=lambda m: (m.retires, m.id))
