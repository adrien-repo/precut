"""`precut demo`: the record-and-rehearse loop on your machine, with stand-in models.

No API key, no cost, no network calls to any provider. A local server plays three models:

  today's model      gpt-4.1-mini: answers exactly as recorded
  official successor gpt-6-luna:   wraps labels and numbers in sentences, writes ~10x the
                                   tokens, and renames a field in long tool calls (the rare
                                   tail a frequency sample would miss)
  alternative        Qwen3 on Nebius: almost identical, but changes two order numbers in long
                                   structured extractions

The rehearsal itself is the real code path: same sampling, comparison, buckets and reports as
`precut run`. Only the models are stand-ins, so the numbers illustrate the method, not any
real model.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import catalog
from .compare import tool_text

STRICT = ("You are a support assistant. Reply with the bare answer only: a single category word, "
          "a number, or the requested JSON. No sentences.")
SYSTEM = "You are a support assistant."
CATEGORIES = {"shipping": ["My package still shows label created after {n} days.", "The courier left box {n} at the wrong building.",
                           "Tracking for parcel {n} says delivered but nothing arrived."],
              "login": ["Password reset email never arrives for account {n}.", "SSO loops back to sign-in for user {n}.",
                        "Two-factor code rejected on device {n}."],
              "bug": ["App crashes when I upload photo {n}.", "Export freezes on workspace {n}.", "Dark mode resets after refresh {n} times."],
              "billing": ["I was charged twice on invoice {n}.", "Refund for duplicate charge {n}, please.", "VAT invoice needed for receipt {n}."]}
TRIAGE = "Classify this support ticket into one category: shipping, login, bug, billing. Reply with the category only."
ORDER = "Extract the 7-digit order number. Reply with the number only."
EXTRACT = 'Read this support thread and return JSON with "order_id" and "category".'
TOOL = "Look up the order mentioned in this thread using the lookup_order tool."
TOOLS = [{"type": "function", "function": {"name": "lookup_order", "description": "Find an order",
          "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}}]
FILLER = ("Previous messages in this thread: the customer explained the situation again, the agent asked for "
          "screenshots, the customer attached them and repeated the account details. ")


def _h(s: str) -> int:
    return int(hashlib.sha1(s.encode()).hexdigest()[:8], 16)


def _cases(seed: int = 3) -> list[dict]:
    """About 140 recorded requests: a common short path and a rare long tail."""
    rnd = random.Random(seed)
    out = []

    def add(task, text, answer, tools=False, json_out=False):
        msg = f"{text}\n\n{task}"                            # instruction last, as in most apps
        req = {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": msg}], "max_tokens": 200}
        if tools:
            req["tools"] = TOOLS
        if json_out:
            req["response_format"] = {"type": "json_object"}
        out.append({"request": req, "answer": answer, "kind": "tool" if tools else "json" if json_out else "plain"})

    for i in range(64):                                     # common path: short ticket triage
        cat = rnd.choice(list(CATEGORIES))
        add(TRIAGE, rnd.choice(CATEGORIES[cat]).format(n=rnd.randint(2, 99)), cat)
    for i in range(52):                                     # common path: short order-number extraction
        oid = str(rnd.randint(1_000_000, 9_999_999))
        noise = rnd.randint(1_000_000, 9_999_999)
        add(ORDER, rnd.choice([f"Hi, order {oid} arrived damaged, customer ID {noise}.",
                               f"Customer {noise} asks about order {oid}.", f"Order {oid} never shipped."]), oid)
    for i in range(16):                                     # tail: long threads, structured output
        oid, cat = str(rnd.randint(1_000_000, 9_999_999)), rnd.choice(list(CATEGORIES))
        thread = FILLER * rnd.randint(25, 60) + f"Final message: order {oid}, " + CATEGORIES[cat][0].format(n=3)
        add(EXTRACT, thread, json.dumps({"order_id": oid, "category": cat}), json_out=True)
    for i in range(8):                                      # rare tail: long threads with a tool call
        oid = str(rnd.randint(1_000_000, 9_999_999))
        add(TOOL, FILLER * rnd.randint(30, 70) + f"The order is {oid}.", {"tool": "lookup_order", "order_id": oid}, tools=True)
    for i in range(3):                                      # rarest: tool call on a short ticket
        oid = str(rnd.randint(1_000_000, 9_999_999))
        add(TOOL, f"Where is {oid}?", {"tool": "lookup_order", "order_id": oid}, tools=True)
    return out


def _answer(model: str, req: dict, truth: dict) -> dict:
    """What each stand-in model replies (OpenAI chat-completions format)."""
    user = req["messages"][-1]["content"]
    system = next((m["content"] for m in req["messages"] if m["role"] == "system"), "")
    a = truth[user]
    h = _h(user)
    strict = "bare answer" in system
    out_tokens = 3
    if isinstance(a, dict):                                 # tool call
        args = {"order_id": a["order_id"]}
        if "luna" in model and len(user) > 2000 and h % 2 == 0:
            args = {"orderId": a["order_id"]}               # the successor renames a field, only in the long tail
        msg = {"role": "assistant", "content": None,
               "tool_calls": [{"id": "call_1", "type": "function",
                               "function": {"name": "lookup_order", "arguments": json.dumps(args)}}]}
        return {"choices": [{"message": msg}], "usage": {"prompt_tokens": len(user) // 4, "completion_tokens": 18}}
    text = a
    if "luna" in model:
        out_tokens = 30
        if not strict and not a.startswith("{") and h % 5 < 2:
            text = f"This ticket is about {a}." if a.isalpha() else f"The order number is {a}."
        if a.startswith("{") and h % 3 == 0:
            text = "```json\n" + a + "\n```"
    if "Qwen" in model and a.startswith("{") and h % 7 == 0:
        d = json.loads(a)
        d["order_id"] = str(int(d["order_id"]) + 1)          # a changed value, not a format problem
        text = json.dumps(d)
    return {"choices": [{"message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": len(user) // 4, "completion_tokens": out_tokens}}


@contextmanager
def _server(truth: dict):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            data = json.dumps(_answer(body["model"], body, truth)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/v1"
    finally:
        srv.shutdown()


@contextmanager
def _env(**kv):
    old = {k: os.environ.get(k) for k in kv}
    os.environ.update(kv)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _models():
    def get(name, host, fallback):
        try:
            m = catalog.find(name, host)
            if m:
                return m
        except Exception:
            pass
        return fallback
    base = get("gpt-4.1-mini", "openai", catalog.Model("gpt-4.1-mini", "gpt-4.1-mini", "openai", 4e-7, 1.6e-6, None, "gpt-6-luna"))
    succ = get("gpt-6-luna", "openai", catalog.Model("gpt-6-luna", "gpt-6-luna", "openai", 1e-7, 4e-7, None, None))
    alt = get("Qwen/Qwen3-235B-A22B-Instruct-2507", "nebius",
              catalog.Model("nebius/Qwen/Qwen3-235B-A22B-Instruct-2507", "qwen3-235b-a22b", "nebius", 2e-7, 6e-7, None, None))
    return base, succ, alt


def run(folder: str = "precut_demo", volume: float = 2000, quiet: bool = False) -> dict:
    """Write a demo recording, rehearse it on stand-in models, save the reports. Returns the result."""
    from . import cases as C, harness
    from .report import save, text
    from .run import Target, rehearse

    say = (lambda *a: None) if quiet else print
    d = Path(folder) / ".precut"
    d.mkdir(parents=True, exist_ok=True)
    (d / ".gitignore").write_text("*\n", encoding="utf-8")
    raw = _cases()
    truth = {c["request"]["messages"][-1]["content"]: c["answer"] for c in raw}
    rec = d / "recordings.jsonl"
    with rec.open("w", encoding="utf-8") as f:
        for c in raw:
            a = c["answer"]
            output = tool_text([{"name": a["tool"], "arguments": {"order_id": a["order_id"]}}]) if isinstance(a, dict) else a
            f.write(json.dumps({"host": "openai", "model": "gpt-4.1-mini", "request": c["request"], "output": output,
                                "usage": {"input": len(c["request"]["messages"][-1]["content"]) // 4, "output": 3}}) + "\n")
    say(f"Recorded {len(raw)} requests to {rec} (what `import precut.record` would save from your app).")

    base, succ, alt = _models()
    targets = [Target(succ, f"{succ.api_id} (stand-in for the official successor)", "successor"),
               Target(alt, f"{alt.api_id} @ Nebius (stand-in)", "candidate"),
               Target(succ, f"{succ.api_id} (stand-in) + strict prompt", "successor", STRICT)]
    with _server(truth) as url, _env(OPENAI_API_KEY="demo", NEBIUS_API_KEY="demo",
                                     PRECUT_BASE_URL_OPENAI=url, PRECUT_BASE_URL_NEBIUS=url):
        allc = C.load(str(rec), model="gpt-4.1-mini")
        cs = harness.stratified(allc, per_bucket=harness.size_for(0.90, 0.98, 4))
        say(f"Sample: {len(cs)} of {len(allc)} unique requests across {len({c.meta['bucket'] for c in cs})} buckets "
            "(length quartile x tools x structured output). Stand-in models, no API calls.\n")
        res = rehearse(cs, base, targets, noise_floor=30, concurrency=8, volume=volume)
    res["gate"], res["floor"] = 0.90, 5
    say(text(res))
    files = save(res, str(d / "reports"))
    say(f"\nReport: {files['html']}\n"
        f"To compare a later run on the same buckets: --length-edges {files['json']}\n"
        "These were stand-in models. To rehearse your own traffic: add `import precut.record` to your app,\n"
        "then `precut run -m YOUR_MODEL -c successor` with your API key.")
    return res
