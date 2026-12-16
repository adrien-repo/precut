"""The abstraction layer: your app calls this, never a model API directly.

    from precut.runtime import Client
    llm = Client("precut.json")
    reply = llm.chat(messages, user_id="u42", task="ticket-triage")
    reply.text, reply.model, reply.variant

Everything about which model runs lives in one routing table (precut.json), re-read when the
file changes: switching, canary percentages and rollback are config edits, never deployments.

Per route:
  primary      the production model, pinned to a dated snapshot ("model@host")
  fallbacks    tried in order if the model is gone (HTTP 404/410) or times out; at least one
               from another provider, never the same identifier as the primary
  candidate    the model being migrated to
  mode         "off" | "shadow" (candidate runs in the background, answers logged and compared,
               never served) | "canary" (canary_pct % of users get the candidate)
  canary_pct   0-100. Rollback = set it to 0.
  experiment_id  salt for stable user bucketing: sha256("experiment_id:user_id") mod 10,000
  prompts      per-model system prompts (the prompt compatibility matrix)
  expect       output contract checked on every answer: {"type": "json", "required": [...]},
               {"type": "number"} or {"type": "label", "values": [...]}

The live log (.precut/live.jsonl) records per call: route, variant, models, tokens, latency,
fallback use, refusal and contract checks. No prompt or answer text unless log_text is true.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from . import catalog
from .compare import REFUSAL, _json, _number, compare
from .run import call, resolve

DATED = re.compile(r"(\d{8}|\d{4}-\d{2}-\d{2}|-\d{4}$|-\d{3,4}(?=\b)|@\d{8}|-v\d+:\d+)")


class ChainExhausted(RuntimeError):
    pass


class ModelError(RuntimeError):
    def __init__(self, msg, status=None):
        super().__init__(msg)
        self.status = status


@dataclass
class Reply:
    text: str
    model: str            # the model that actually served the request
    variant: str          # "control" | "canary"
    fallback_used: bool
    tokens_in: int
    tokens_out: int
    seconds: float


def is_pinned(spec: str) -> bool:
    """True for dated snapshots ('claude-sonnet-4-20250514', 'gpt-4.1-mini-2025-04-14')."""
    return bool(DATED.search(spec.partition("@")[0]))


def pinned_alternative(spec: str) -> str | None:
    """The dated snapshot behind an alias, when the catalog lists one."""
    name, _, host = spec.partition("@")
    m = catalog.find(name, host or None)
    if not m:
        return None
    dated = [x for x in catalog.load().values() if x.name == m.name and x.host == m.host and is_pinned(x.api_id)]
    if not dated:
        return None
    best = max(dated, key=lambda x: x.api_id)        # latest snapshot
    return best.api_id + (f"@{host}" if host else "")


def check_route(name: str, r: dict) -> list[str]:
    """Problems with a route, per the migration best practices."""
    w = []
    primary = r.get("primary")
    if not primary:
        return [f"{name}: no primary model"]
    if not is_pinned(primary):
        alt = pinned_alternative(primary)
        w.append(f"{name}: primary '{primary}' is an alias that can change underneath you; pin a dated snapshot"
                 + (f" (e.g. '{alt}')" if alt else ""))
    fbs = r.get("fallbacks") or []
    if not fbs:
        w.append(f"{name}: no fallback; add one from another provider")
    ids = [primary.partition("@")[0]] + [f.partition("@")[0] for f in fbs]
    if len(set(ids)) < len(ids):
        w.append(f"{name}: a fallback uses the same identifier as the primary, which gives no protection")
    hosts = {(s.partition("@")[2] or (catalog.find(s) or catalog.Model("", "", "?", 0, 0, None, None)).host)
             for s in [primary] + fbs}
    if fbs and len(hosts) < 2:
        w.append(f"{name}: primary and fallbacks share one provider; add a different provider")
    pm = catalog.find(primary.partition("@")[0], primary.partition("@")[2] or None)
    if pm:
        date, _, _ = catalog.retirement(pm)
        if date:
            w.append(f"{name}: primary retires {date}")
    pct = r.get("canary_pct", 0)
    if r.get("mode") == "canary" and not r.get("candidate"):
        w.append(f"{name}: canary mode without a candidate")
    if not 0 <= pct <= 100:
        w.append(f"{name}: canary_pct must be 0-100")
    return w


def bucket(experiment_id: str, user_id: str) -> int:
    """Stable 0-9999 bucket: the same user always gets the same variant."""
    return int(hashlib.sha256(f"{experiment_id}:{user_id}".encode()).hexdigest(), 16) % 10_000


def contract_ok(text: str, expect: dict | None) -> bool | None:
    if not expect:
        return None
    t = expect.get("type")
    if t == "json":
        j = _json(text)
        return isinstance(j, dict) and all(k in j for k in expect.get("required", []))
    if t == "number":
        return _number(text) is not None
    if t == "label":
        vals = [v.lower() for v in expect.get("values", [])]
        return text.strip().lower().rstrip(".") in vals if vals else len(text.split()) <= 6
    return None


class Client:
    def __init__(self, config: str = "precut.json", log: str | None = None):
        self.path = Path(config)
        self._mtime = None
        self._cfg = {}
        self._lock = threading.Lock()
        self._shadow = ThreadPoolExecutor(max_workers=4)
        self._log_path = Path(log) if log else None
        self._reload()

    # ---- config ----------------------------------------------------------------
    def _reload(self):
        m = self.path.stat().st_mtime if self.path.exists() else None
        if m != self._mtime:
            with self._lock:
                self._cfg = json.loads(self.path.read_text(encoding="utf-8")) if m else {"routes": {}}
                self._mtime = m
                for name, r in self._cfg.get("routes", {}).items():
                    for w in check_route(name, r):
                        if os.environ.get("PRECUT_QUIET") != "1":
                            print(f"precut: {w}")

    @property
    def config(self) -> dict:
        self._reload()
        return self._cfg

    def _log(self, rec: dict):
        p = self._log_path or Path(self.config.get("log", ".precut/live.jsonl"))
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with self._lock, p.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass

    # ---- calling -----------------------------------------------------------------
    @staticmethod
    def _with_prompt(messages, prompts: dict, spec: str):
        p = prompts.get(spec) or prompts.get(spec.partition("@")[0])
        if not p:
            return messages
        text = Path(p).read_text(encoding="utf-8") if isinstance(p, str) and p.endswith((".txt", ".md")) and Path(p).exists() else p
        rest = [m for m in messages if m.get("role") != "system"]
        return [{"role": "system", "content": text}] + rest

    def _one(self, spec, messages, params, prompts, timeout):
        t = resolve(spec)
        req = {"messages": self._with_prompt(messages, prompts, spec), **params}
        r = call(t, req, timeout=timeout)
        return t, r

    def chat(self, messages: list, user_id: str | None = None, task: str | None = None,
             route: str = "default", **params) -> Reply:
        cfg = self.config
        r = cfg.get("routes", {}).get(route)
        if not r:
            raise KeyError(f"no route '{route}' in {self.path}")
        uid = user_id or hashlib.sha1(json.dumps(messages, sort_keys=True).encode()).hexdigest()
        variant = "control"
        first = r["primary"]
        if r.get("mode") == "canary" and r.get("candidate") and \
                bucket(r.get("experiment_id", "default"), uid) < float(r.get("canary_pct", 0)) * 100:
            variant, first = "canary", r["candidate"]
        chain = [first] + [f for f in (r.get("fallbacks") or []) if f != first]
        if variant == "canary" and r["primary"] not in chain:
            chain.insert(1, r["primary"])
        prompts, timeout = r.get("prompts", {}), r.get("timeout", 60)
        size = sum(len(m.get("content", "")) for m in messages if isinstance(m.get("content"), str))
        base_rec = dict(ts=time.time(), route=route, variant=variant, task=task, input_chars=size,
                        requested=first)
        served, result, fallback_used = None, None, False
        for i, spec in enumerate(chain):
            t, res = self._one(spec, messages, params, prompts, timeout)
            if "error" not in res:
                served, result, fallback_used = spec, res, i > 0
                break
            status, timed_out = res.get("status"), res.get("timeout")
            self._log({**base_rec, "event": "fallback" if (status in (404, 410) or timed_out) else "error",
                       "model": spec, "status": status, "timeout": bool(timed_out), "error": res["error"][:200]})
            if status in (404, 410) or timed_out:
                continue          # model gone or too slow: next in chain
            raise ModelError(f"{spec}: {res['error']}", status)   # other 4xx/5xx: surface immediately
        if result is None:
            raise ChainExhausted(f"route '{route}': every model failed ({', '.join(chain)})")
        text = result["text"]
        rec = {**base_rec, "event": "call", "model": served, "fallback_used": fallback_used,
               "tokens_in": result["in"], "tokens_out": result["out"], "seconds": result["seconds"],
               "refusal": bool(REFUSAL.search(text or "")), "contract_ok": contract_ok(text, r.get("expect"))}
        if cfg.get("log_text"):
            rec["text"] = text
        self._log(rec)
        if r.get("mode") == "shadow" and r.get("candidate") and variant == "control":
            self._shadow.submit(self._shadow_call, r, route, messages, params, text, base_rec)
        return Reply(text, served, variant, fallback_used, result["in"], result["out"], result["seconds"])

    def _shadow_call(self, r, route, messages, params, served_text, base_rec):
        """Candidate runs on live traffic; its answer is logged and compared, never served."""
        try:
            t, res = self._one(r["candidate"], messages, params, r.get("prompts", {}), r.get("timeout", 60))
            rec = {**base_rec, "event": "shadow", "variant": "shadow", "model": r["candidate"]}
            if "error" in res:
                rec.update(error=res["error"][:200])
            else:
                cmp = compare(served_text, res["text"])
                rec.update(tokens_in=res["in"], tokens_out=res["out"], seconds=res["seconds"],
                           verdict=cmp["verdict"], similarity=cmp["similarity"],
                           refusal=bool(REFUSAL.search(res["text"] or "")),
                           contract_ok=contract_ok(res["text"], r.get("expect")))
            self._log(rec)
        except Exception:
            pass

    def close(self):
        self._shadow.shutdown(wait=True)
