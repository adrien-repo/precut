"""`import precut.record`: save real calls as your rehearsal set.

Wraps the OpenAI and Anthropic Python SDKs (sync and async; streaming captured too) and appends
each request and its answer to `.precut/recordings.jsonl` in the current folder.

These files contain your prompts and answers. They never leave your machine: nothing in
precut uploads them. Add `.precut/` to your .gitignore.

Options (environment):
  PRECUT_DIR=path       where to write (default: ./.precut)
  PRECUT_SAMPLE=0.2     record a random 20% of calls (default: all)
  PRECUT_MAX=2000       stop recording after this many cases (default 2000)
  PRECUT_OFF=1          disable without removing the import
"""
from __future__ import annotations

import functools
import json
import os
import random
import threading
import time
from pathlib import Path

from .hosts import HOSTS

DIR = Path(os.environ.get("PRECUT_DIR", ".precut"))
FILE = DIR / "recordings.jsonl"
SAMPLE = float(os.environ.get("PRECUT_SAMPLE", "1"))
MAX = int(os.environ.get("PRECUT_MAX", "2000"))
_lock = threading.Lock()
_count = [None]
URLS = {"api.openai.com": "openai", "api.anthropic.com": "anthropic", "openrouter.ai": "openrouter",
        "nebius": "nebius", "together": "together_ai", "groq.com": "groq", "fireworks.ai": "fireworks_ai",
        "deepinfra": "deepinfra", "generativelanguage": "gemini", "mistral.ai": "mistral", "api.x.ai": "xai",
        "deepseek.com": "deepseek", "cerebras": "cerebras", "sambanova": "sambanova", "novita": "novita",
        "hyperbolic": "hyperbolic"}


def _host(client, default):
    u = str(getattr(client, "base_url", "")).lower()
    return next((h for frag, h in URLS.items() if frag in u), default)


def _full():
    if _count[0] is None:
        _count[0] = sum(1 for _ in FILE.open(encoding="utf-8")) if FILE.exists() else 0
    return _count[0] >= MAX


def _save(rec: dict):
    try:
        with _lock:
            if _full():
                return
            DIR.mkdir(parents=True, exist_ok=True)
            gi = DIR / ".gitignore"
            if not gi.exists():
                gi.write_text("*\n", encoding="utf-8")          # never commit recordings by accident
            with FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            _count[0] += 1
    except Exception:
        pass  # recording must never break the program


KEEP = ("messages", "system", "max_tokens", "max_completion_tokens", "temperature", "top_p",
        "response_format", "tools", "tool_choice", "stop", "reasoning_effort", "seed")


def _request(kwargs):
    return {k: kwargs[k] for k in KEEP if k in kwargs}


def _text_openai(res):
    try:
        msg = res.choices[0].message
        text = msg.content or ""
        calls = getattr(msg, "tool_calls", None) or []
        if calls:
            from .compare import tool_text
            return tool_text([{"name": c.function.name, "arguments": c.function.arguments} for c in calls], text)
        return text
    except Exception:
        return ""


def _text_anthropic(res):
    try:
        text = "".join(b.text for b in res.content if getattr(b, "type", "") == "text")
        calls = [b for b in res.content if getattr(b, "type", "") == "tool_use"]
        if calls:
            from .compare import tool_text
            return tool_text([{"name": b.name, "arguments": b.input} for b in calls], text)
        return text
    except Exception:
        return ""


def _usage(u):
    g = lambda *ks: next((getattr(u, k, None) for k in ks if getattr(u, k, None) is not None), None)
    return {"input": g("prompt_tokens", "input_tokens"), "output": g("completion_tokens", "output_tokens")}


class _Stream:
    def __init__(self, inner, on_end, kind):
        self.inner, self.on_end, self.kind, self.parts, self.done, self.usage = inner, on_end, kind, [], False, None

    def _take(self, ev):
        try:
            if self.kind == "openai":
                if ev.choices and ev.choices[0].delta and ev.choices[0].delta.content:
                    self.parts.append(ev.choices[0].delta.content)
                if getattr(ev, "usage", None):
                    self.usage = ev.usage
            elif getattr(ev, "type", "") == "content_block_delta" and getattr(ev.delta, "text", None):
                self.parts.append(ev.delta.text)
        except Exception:
            pass

    def __iter__(self):
        try:
            for ev in self.inner:
                self._take(ev)
                yield ev
        finally:
            self._end()

    async def _agen(self):
        try:
            async for ev in self.inner:
                self._take(ev)
                yield ev
        finally:
            self._end()

    def __aiter__(self):
        return self._agen()

    def _end(self):
        if not self.done:
            self.done = True
            self.on_end("".join(self.parts), self.usage)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self._end()

    def __getattr__(self, k):
        return getattr(self.inner, k)


def _wrap(fn, kind, is_async):
    text_of = _text_anthropic if kind == "anthropic" else _text_openai

    def make_rec(self, kwargs, t0, text, usage):
        return dict(ts=time.time(), host=_host(getattr(self, "_client", None), kind),
                    model=kwargs.get("model"), request=_request(kwargs), output=text,
                    usage=_usage(usage) if usage else None, seconds=round(time.perf_counter() - t0, 3))

    def after(self, kwargs, res, t0):
        if os.environ.get("PRECUT_OFF") == "1" or random.random() > SAMPLE:
            return res
        if kwargs.get("stream"):
            return _Stream(res, lambda text, u: _save(make_rec(self, kwargs, t0, text, u)), kind)
        _save(make_rec(self, kwargs, t0, text_of(res), getattr(res, "usage", None)))
        return res

    if is_async:
        @functools.wraps(fn)
        async def w(self, *a, **kw):
            t0 = time.perf_counter()
            return after(self, kw, await fn(self, *a, **kw), t0)
    else:
        @functools.wraps(fn)
        def w(self, *a, **kw):
            t0 = time.perf_counter()
            return after(self, kw, fn(self, *a, **kw), t0)
    w.__precut__ = True
    return w


def install():
    targets = []
    try:
        from openai.resources.chat.completions import AsyncCompletions, Completions
        targets += [(Completions, "openai", False), (AsyncCompletions, "openai", True)]
    except ImportError:
        pass
    try:
        from anthropic.resources.messages import AsyncMessages, Messages
        targets += [(Messages, "anthropic", False), (AsyncMessages, "anthropic", True)]
    except ImportError:
        pass
    for cls, kind, is_async in targets:
        fn = cls.create
        if not getattr(fn, "__precut__", False):
            cls.create = _wrap(fn, kind, is_async)
    return len(targets)


install()
