"""Replay your real requests on candidate models and measure what changes.

Calls go straight from your machine to each provider with your own API keys.
"""
from __future__ import annotations

import json
import os
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import catalog
from .cases import Case, daily_volume
from .compare import tool_text, RANK, compare
from .hosts import HOSTS


@dataclass
class Target:
    model: catalog.Model
    label: str                    # as shown in reports
    role: str = "candidate"       # "candidate" | "baseline" | "successor"
    system: str | None = None     # replacement system prompt (to test a new prompt separately)

    @property
    def host(self):
        return HOSTS.get(self.model.host)


def resolve(spec: str, baseline: catalog.Model | None = None) -> Target:
    """'successor' | 'model@host' | 'model' | a catalog id."""
    if spec == "successor":
        if not baseline:
            raise ValueError("'successor' needs a known baseline model")
        s = catalog.successor_of(baseline)
        if not s:
            raise ValueError(f"no official successor listed for {baseline.id}")
        return Target(s, f"{s.api_id} @ {HOSTS[s.host].label if s.host in HOSTS else s.host} (official successor)", "successor")
    model, _, host = spec.partition("@")
    m = catalog.find(model, host or None)
    if m is None:
        raise ValueError(f"unknown model: {spec}")
    if not host:  # prefer a host whose key is set
        alts = [x for x in catalog.load().values() if x.name == m.name and x.host in HOSTS and HOSTS[x.host].has_key()]
        if alts:
            m = min(alts, key=lambda x: x.input * 3 + x.output)
    return Target(m, f"{m.api_id} @ {HOSTS[m.host].label if m.host in HOSTS else m.host}")


# ---- calling a model --------------------------------------------------------------

def _post(url, body, headers, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def call(t: Target, request: dict, timeout: int = 120) -> dict:
    """One request on one target. Returns {text, in, out, seconds} or {error}."""
    h = t.host
    if h is None:
        return {"error": f"no API route for host {t.model.host}"}
    key = os.environ.get(h.env)
    if not key:
        return {"error": f"{h.env} not set"}
    if t.system is not None:
        request = {**request, "messages": [{"role": "system", "content": t.system}] +
                   [m for m in request.get("messages", []) if m.get("role") != "system"]}
    t0 = time.perf_counter()
    try:
        if h.sdk == "anthropic":
            msgs = [m for m in request.get("messages", []) if m.get("role") != "system"]
            system = "\n\n".join(m["content"] for m in request.get("messages", []) if m.get("role") == "system"
                                 and isinstance(m.get("content"), str))
            body = {"model": t.model.api_id, "messages": msgs,
                    "max_tokens": request.get("max_tokens") or request.get("max_completion_tokens") or 2048}
            if system or request.get("system"):
                body["system"] = request.get("system") or system
            for k in ("temperature", "top_p", "stop_sequences"):
                if k in request:
                    body[k] = request[k]
            base = (os.environ.get(f"PRECUT_BASE_URL_{h.key.upper()}") or h.base_url or "https://api.anthropic.com").rstrip("/")
            r = _post(base + "/v1/messages", body, {"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout)
            text = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")
            uses = [b for b in r.get("content", []) if b.get("type") == "tool_use"]
            if uses:
                text = tool_text([{"name": b.get("name"), "arguments": b.get("input")} for b in uses], text)
            u = r.get("usage", {})
            tin, tout = u.get("input_tokens", 0), u.get("output_tokens", 0)
        else:
            body = {k: v for k, v in request.items() if k != "system"}
            if request.get("system"):
                body["messages"] = [{"role": "system", "content": request["system"]}] + list(request.get("messages", []))
            body["model"] = t.model.api_id
            base = (os.environ.get(f"PRECUT_BASE_URL_{h.key.upper()}") or h.base_url or "https://api.openai.com/v1").rstrip("/")
            r = _post(base + "/chat/completions", body, {"Authorization": f"Bearer {key}"}, timeout)
            msg = (r.get("choices") or [{}])[0].get("message", {})
            text = msg.get("content") or ""
            if msg.get("tool_calls"):
                text = tool_text([{"name": (c.get("function") or {}).get("name"),
                                   "arguments": (c.get("function") or {}).get("arguments")} for c in msg["tool_calls"]], text)
            u = r.get("usage", {}) or {}
            tin, tout = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}: {e.read()[:200].decode(errors='ignore')}", "status": e.code}
    except (TimeoutError, OSError) as e:
        timeout_hit = isinstance(e, TimeoutError) or "timed out" in str(e).lower()
        return {"error": str(e)[:200], "timeout": timeout_hit}
    except Exception as e:
        return {"error": str(e)[:200]}
    return {"text": text, "in": tin, "out": tout, "seconds": round(time.perf_counter() - t0, 3)}


# ---- the rehearsal ---------------------------------------------------------------

@dataclass
class Outcome:
    case: Case
    verdict: str
    note: str
    similarity: float
    length_ratio: float | None
    text: str | None
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0
    seconds: float | None = None
    checks_ok: bool = True
    check_msgs: list = field(default_factory=list)
    newly_failing: bool = False      # today's answer passed the checks, this one does not
    judge_score: float | None = None
    judge_reason: str = ""
    passed: bool = False


@dataclass
class Result:
    target: Target
    outcomes: list[Outcome] = field(default_factory=list)
    input_ratio: float | None = None

    def share(self, *verdicts) -> float:
        n = len(self.outcomes)
        return sum(1 for o in self.outcomes if o.verdict in verdicts) / n if n else 0.0

    @property
    def ok(self) -> float:
        return self.share("same", "close")

    @property
    def breaks(self) -> float:
        return self.share("format", "refusal", "error")

    def _ok_calls(self):
        return [o for o in self.outcomes if o.verdict != "error"]

    @property
    def pass_rate(self) -> float:
        n = len(self.outcomes)
        return sum(1 for o in self.outcomes if o.passed) / n if n else 0.0

    @property
    def newly_failing(self) -> int:
        return sum(1 for o in self.outcomes if o.newly_failing)

    @property
    def judged(self) -> bool:
        return any(o.judge_score is not None for o in self.outcomes)

    @property
    def cost_per_call(self) -> float | None:
        c = self._ok_calls()
        return sum(o.cost for o in c) / len(c) if c else None

    @property
    def tokens_out_median(self) -> float | None:
        v = [o.tokens_out for o in self._ok_calls() if o.tokens_out]
        return statistics.median(v) if v else None

    @property
    def seconds_median(self) -> float | None:
        v = [o.seconds for o in self._ok_calls() if o.seconds]
        return statistics.median(v) if v else None


def estimate_spend(cases: list[Case], targets: list[Target]) -> float:
    """Rough upper estimate of what the rehearsal itself will cost."""
    total = 0.0
    for t in targets:
        for c in cases:
            tin = len(json.dumps(c.request.get("messages", ""))) / 3.5
            tout = max(len(c.output) / 3.5, 50) * 2          # allow candidates to be twice as wordy
            total += tin * t.model.input + tout * t.model.output
    return total


def rehearse(cases: list[Case], baseline: catalog.Model | None, targets: list[Target],
             noise_floor: int = 30, concurrency: int = 4, progress=None, volume: float | None = None,
             checks=None, judge=None, threshold: float = 0.85) -> dict:
    """checks: list of f(case, text) -> (ok, msg); judge: a Target from another model family."""
    from .harness import assign_buckets, judge as run_judge, run_checks
    if any("bucket" not in c.meta for c in cases):
        assign_buckets(cases)
    base_pass = {c.id: run_checks(checks, c, c.output)[0] for c in cases} if checks else {}
    """Run every case on every target, plus the baseline on a sample (its own noise)."""
    jobs = [(t, c) for t in targets for c in cases]
    noise_target = None
    if baseline and noise_floor and HOSTS.get(baseline.host) and HOSTS[baseline.host].has_key():
        noise_target = Target(baseline, f"{baseline.api_id} (today's model, re-run)", "baseline")
        jobs += [(noise_target, c) for c in cases[:noise_floor]]
    results = {id(t): Result(t) for t in targets + ([noise_target] if noise_target else [])}
    done = [0]

    def work(job):
        t, c = job
        r = call(t, c.request)
        if "error" in r:
            cmp = compare(c.output, None)
            o = Outcome(c, "error", r["error"], 0.0, None, None, checks_ok=False)
        else:
            cmp = compare(c.output, r["text"])
            o = Outcome(c, cmp["verdict"], cmp["note"], cmp["similarity"], cmp["length_ratio"], r["text"],
                        r["in"], r["out"], r["in"] * t.model.input + r["out"] * t.model.output, r["seconds"])
            if checks:
                o.checks_ok, o.check_msgs = run_checks(checks, c, r["text"])
                o.newly_failing = base_pass.get(c.id, True) and not o.checks_ok
            if judge is not None and o.verdict not in ("same", "error"):
                o.judge_score, o.judge_reason = run_judge(judge, c, r["text"])
        if o.verdict == "error":
            o.passed = False
        elif judge is not None:
            score = 1.0 if o.verdict == "same" else (o.judge_score or 0.0)
            o.passed = score >= threshold and not o.newly_failing
        else:
            o.passed = o.verdict in ("same", "close") and not o.newly_failing   # a check today's answer also fails is not a regression
        done[0] += 1
        if progress:
            progress(done[0], len(jobs))
        return t, o

    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        for t, o in ex.map(work, jobs):
            results[id(t)].outcomes.append(o)

    baseline_cost = None
    noise_res = results[id(noise_target)] if noise_target else None
    if noise_res and noise_res.cost_per_call:
        baseline_cost = noise_res.cost_per_call          # measured: today's model, same requests
    elif baseline:
        known = [c for c in cases if c.out_tokens]
        if known:
            baseline_cost = statistics.mean(
                (len(json.dumps(c.request.get("messages", ""))) / 3.5) * baseline.input + c.out_tokens * baseline.output
                for c in known)
    # tokenizer drift: input tokens for the same request, candidate vs today's model
    # measured in the same session on the same requests; recorded counts only without a re-run
    base_in = {o.case.id: o.tokens_in for o in (noise_res.outcomes if noise_res else []) if o.tokens_in}
    if not base_in:
        base_in = {c.id: c.meta["tokens_in"] for c in cases if c.meta.get("tokens_in")}
    for res in results.values():
        ratios = [o.tokens_in / base_in[o.case.id] for o in res.outcomes if o.tokens_in and base_in.get(o.case.id)]
        res.input_ratio = statistics.median(ratios) if ratios else None
    return dict(
        judge=judge.label if judge is not None else None, threshold=threshold,
        checks=[getattr(c, "__name__", "check") for c in (checks or [])],
        baseline=baseline, cases=len(cases), daily_volume=volume or daily_volume(cases),
        baseline_cost_per_call=baseline_cost,
        noise=results[id(noise_target)] if noise_target else None,
        candidates=[results[id(t)] for t in targets],
        ran_at=time.strftime("%Y-%m-%d %H:%M"),
    )


def _inflation(res: Result, noise: Result | None) -> str:
    notes = []
    ir = getattr(res, "input_ratio", None)
    if ir and ir >= 1.3:
        notes.append(f"the same prompts count {ir:.1f}x the input tokens (tokenizer change)")
    if noise and noise.tokens_out_median and res.tokens_out_median and res.tokens_out_median >= 1.5 * noise.tokens_out_median:
        notes.append(f"answers use {res.tokens_out_median / noise.tokens_out_median:.1f}x the output tokens")
    return ("; " + "; ".join(notes)) if notes else ""


def bucket_bar(res: Result, noise: Result | None, gate: float = 0.90) -> float:
    """The pass rate each bucket must clear: the gate when cases are judged or checked, otherwise
    today's model's own match rate minus 3 points, never above the gate."""
    judged = res.judged or res.newly_failing or any(o.check_msgs for o in res.outcomes)
    return gate if judged else min(gate, (noise.ok if noise and noise.outcomes else 1.0) - 0.03)


def verdict(res: Result, noise: Result | None, gate: float = 0.90, floor: int = 5) -> tuple[str, str]:
    """('safe' | 'review' | 'risky', reason). Judged against today's model's own variability,
    overall and then bucket by bucket, so a weak or thin bucket cannot hide inside a good average.
    A bucket only counts as passing when the low end of its 95% range clears the bar: 39/40 is
    97.5% but could really be 87%, so it does not clear a 90% bar."""
    v, why = _overall(res, noise, gate)
    if v == "risky" or res.target.role == "baseline":
        return v, why
    from .harness import bucket_stats, coverage, pct
    bar = bucket_bar(res, noise, gate)
    stats = bucket_stats(res.outcomes, floor, bar)
    if len(stats) <= 1 and not any(b["thin"] for b in stats) and all(b["status"] == "clears" for b in stats):
        return v, why
    weak = [b for b in stats if b["status"] == "below"]
    unproven = [b for b in stats if b["status"] == "unproven"]
    thin = [b for b in stats if b["status"] == "thin"]
    notes = []
    if weak:
        notes.append("weak bucket(s): " + "; ".join(f"{b['bucket']} {b['pass_rate']:.0%} pass ({b['cases']} cases)" for b in weak[:3]))
    if unproven:
        share = sum(b["traffic_share"] for b in unproven)
        ex = max(unproven, key=lambda b: b["traffic_share"])
        notes.append(f"{share:.0%} of recorded traffic is in {len(unproven)} bucket(s) that pass but are too small to show "
                     f"they clear {bar:.0%} (e.g. {ex['bucket']}: {ex['passed']}/{ex['cases']}, could be as low as {pct(ex['low'], bar)})")
    if thin:
        notes.append(f"{coverage(stats)['unjudged_share']:.0%} of recorded traffic is in {len(thin)} bucket(s) "
                     f"with fewer than {floor} cases, too few to judge: "
                     + "; ".join(f"{b['bucket']} ({b['cases']})" for b in thin[:3]))
    if not notes:
        return v, why
    if any(b["pass_rate"] < bar - 0.25 for b in weak):
        return "risky", why + "; " + "; ".join(notes)
    return "review", why + "; " + "; ".join(notes)


def _overall(res: Result, noise: Result | None, gate: float = 0.90) -> tuple[str, str]:
    infl = _inflation(res, noise)
    if res.share("error") > 0.2:
        return "risky", f"{res.share('error'):.0%} of calls failed" + infl
    if res.judged or res.newly_failing or any(o.check_msgs for o in res.outcomes):
        pr = res.pass_rate
        today = noise.pass_rate if noise and noise.outcomes else 1.0
        nf = f", {res.newly_failing} newly failing check(s)" if res.newly_failing else ""
        if pr >= gate and res.breaks <= 0.02 and not res.newly_failing and today - pr <= 0.03 and not infl:
            return "safe", f"{pr:.0%} of cases pass (gate {gate:.0%}), as good as today's model ({today:.0%})"
        if pr >= gate and today - pr > 0.03:
            return "review", (f"{pr:.0%} pass, above the {gate:.0%} gate but below today's model ({today:.0%}): "
                              f"{sum(not o.passed for o in res.outcomes)} case(s) to look at{nf}{infl}")
        if pr >= gate - 0.15:
            return "review", f"{pr:.0%} of cases pass (gate {gate:.0%}){nf}{infl}"
        return "risky", f"{pr:.0%} of cases pass (gate {gate:.0%}){nf}{infl}"
    floor = noise.ok if noise else 1.0
    gap = floor - res.ok
    changed = res.share("changed")
    if res.breaks <= 0.02 and gap <= 0.03 and not infl:
        return "safe", "answers match as closely as today's model matches itself"
    if res.breaks <= 0.10 and gap <= 0.15:
        parts = []
        if changed:
            parts.append(f"{changed:.0%} of answers have different content (values, labels or wording)")
        if res.breaks:
            parts.append(f"{res.breaks:.0%} format breaks or refusals")
        if not parts:
            parts.append("answers match")
        return "review", "; ".join(parts) + infl + ": check the examples before switching"
    return "risky", f"{res.breaks:.0%} format breaks or refusals, {1 - res.ok:.0%} of answers differ" + infl


def worst(res: Result, n: int = 5) -> list[Outcome]:
    return sorted(res.outcomes, key=lambda o: (-RANK[o.verdict], o.similarity))[:n]
