"""Stand-in model servers and a realistic recorded set, for tests and the demo's sample report.

Behaviours (deterministic per request):
  gpt-4.1-mini (today's model, re-run): identical answers
  gpt-6-luna (official successor): often wraps numbers and labels in a sentence, sometimes renames a
      JSON field, about 3x the output tokens
  Qwen3-235B on Nebius: same answers, ~6% different values
"""
import hashlib, json, random, re, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PRODUCTS = ["CloudSync Pro", "DataVault", "PulseMonitor", "MetricStream", "EdgeRelay"]

TICKETS = {
    "shipping": [
        "Courier left the box at the wrong building.",
        "Package still shows label created after four days.",
        "Tracking says delivered but nothing arrived at the front desk.",
    ],
    "login": [
        "Password reset email never arrives in my inbox.",
        "SSO redirect loops back to the sign-in screen.",
    ],
    "bug": [
        "App crashes when uploading a profile photo.",
        "Export button freezes the tab on large workspaces.",
        "Dark mode toggle resets every time I refresh.",
    ],
    "feature request": [
        "Would love dark mode on the mobile app!",
        "Please add CSV export to the weekly activity view.",
        "Support webhook retries with custom backoff intervals.",
    ],
}

ORDER_NOTES = [
    "Hi team, my package from Tuesday still shows label created. Reference #{order_id}, tracking 1Z999AA10123456784.",
    "Wrong item arrived in box 2 of order {order_id}. Please send a return label.",
    "Customer ID {cust_id} calling about order {order_id} (RMA #{rma_id}).",
    "Customer ID {cust_id} asking for status on order {order_id} (ticket #{rma_id}).",
    "Customer ID {cust_id} reported damaged packaging on order {order_id}.",
    "Customer ID {cust_id} needs an address update for order {order_id}.",
    "Customer ID {cust_id} requested expedited shipping on order {order_id}.",
]


def make_cases(n=120, seed=3):
    rnd, out, t0 = random.Random(seed), [], time.time() - 2 * 86400
    categories = ["shipping", "login", "bug", "feature request"]
    for i in range(n):
        prod = rnd.choice(PRODUCTS)
        k = i % 3
        if k == 0:
            order_id = str(rnd.randint(1000000, 9999999))
            cust_id = str(rnd.randint(1000000, 9999999))
            rma_id = str(rnd.randint(1000000, 9999999))
            note = rnd.choice(ORDER_NOTES).format(order_id=order_id, cust_id=cust_id, rma_id=rma_id)
            prompt = f"{note}\n\nExtract the 7-digit order number. Answer with the number only."
            out_text = order_id
        elif k == 1:
            cat = rnd.choice(categories)
            issue = rnd.choice(TICKETS[cat])
            prompt = f"Classify this support ticket into one category: shipping, login, bug, feature request. One word.\n\nTicket #{i}: {issue}"
            out_text = cat
        else:
            order_id = str(rnd.randint(1000000, 9999999))
            cat = rnd.choice(categories)
            priority = rnd.choice(["low", "medium", "high"])
            prompt = (
                f"Return JSON with fields order_id, category, priority, product for: "
                f"Order {order_id} on {prod} ({cat}, {priority} priority)."
            )
            out_text = json.dumps({"order_id": order_id, "category": cat, "priority": priority, "product": prod})
        out.append(dict(
            ts=t0 + i * 2 * 86400 / n,
            host="openai",
            model="gpt-4.1-mini",
            request={"messages": [{"role": "user", "content": prompt}], "max_tokens": 200},
            output=out_text,
            usage={"input": len(prompt) // 4, "output": max(len(out_text) // 4, 2)},
            seconds=0.6,
        ))
    return out


def behave(model, prompt, base):
    h = int(hashlib.sha1((model + prompt).encode()).hexdigest(), 16) % 100
    is_json, is_num = base.startswith("{"), base.isdigit()
    if "luna" in model:
        if is_num and h < 45:
            return f"The 7-digit order number is {base}."
        if is_json and h < 25:
            d = json.loads(base)
            d["order_number"] = d.pop("order_id")
            return json.dumps(d)
        if is_json and h < 50:
            return "```json\n" + base + "\n```"
        if not is_num and not is_json and h < 45:
            return f"This ticket is about {base}."
        return base
    if "qwen" in model.lower():
        if is_num and h < 12:
            m = re.search(r"Customer ID (\d{7})", prompt)
            if m:
                return m.group(1)
            return str(int(base) + 101)
        if is_json and h < 8:
            d = json.loads(base)
            d["priority"] = "urgent" if d.get("priority") == "high" else "normal"
            return json.dumps(d)
        return base
    return base   # today's model re-run


class Fake:
    def __init__(self, cases, prompt_tokens=None, gone=(), broken=()):
        self.prompt_tokens = prompt_tokens      # e.g. 1500 to mimic long support threads
        self.gone, self.broken = set(gone), set(broken)   # model ids answering 404 / 400
        self.calls = []
        self.answers = {c["request"]["messages"][-1]["content"]: c["output"] for c in cases}
        fake = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.calls.append(body)
                if body["model"] in fake.gone or body["model"] in fake.broken:
                    code = 404 if body["model"] in fake.gone else 400
                    self.send_response(code); self.end_headers(); self.wfile.write(b'{"error":"x"}'); return
                prompt = body["messages"][-1]["content"]
                if prompt.startswith("You compare an AI answer"):          # acting as a judge
                    ref = prompt.split("Reference answer:\n")[1].split("\n\nCandidate answer:")[0].strip()
                    cand = prompt.split("Candidate answer:\n")[1].strip()
                    score = 10 if cand == ref else 6 if ref in cand else 2
                    text = json.dumps({
                        "accuracy": score,
                        "completeness": score,
                        "format": score,
                        "score": score,
                        "reason": "matches" if score == 10 else "same value, different format" if score == 6 else "different value",
                    })
                else:
                    text = behave(body["model"], prompt, fake.answers.get(prompt, "unknown"))
                    system = next((m["content"] for m in body["messages"] if m.get("role") == "system"), "")
                    if "bare value" in system and "luna" in body["model"]:   # a fixed prompt cures the successor's chattiness
                        text = fake.answers.get(prompt, text)
                mult = 3 if "luna" in body["model"] else 1
                data = json.dumps({
                    "choices": [{"message": {"role": "assistant", "content": text}}],
                    "usage": {
                        "prompt_tokens": fake.prompt_tokens or len(prompt) // 4,
                        "completion_tokens": max(len(text) // 4, 2) * mult,
                    },
                }).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/v1"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
