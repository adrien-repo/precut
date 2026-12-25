"""What makes a rehearsal trustworthy: a reviewed golden set, explicit checks, a fair judge.

Golden set   real requests, stratified across request types and lengths, frozen to a file that
             someone other than the prompt author reviews (approved: true/false).
Checks       your output contract (JSON fields, a number, one of N labels) and your own Python
             functions; a case "newly fails" when today's answer passed and the candidate's fails.
Judge        an LLM from a different model family than both models being compared, scoring each
             changed answer 0-10 on accuracy, completeness and format; pass at >= 0.85.
"""
from __future__ import annotations

import importlib
import json
import math
import random
import re
from collections import defaultdict
from pathlib import Path

from .cases import Case

# ---- request types and length buckets (for coverage and breakdowns) -----------------------

def category(c: Case) -> str:
    """A request's type: its tag if recorded, else the opening words of its instruction."""
    if c.meta.get("task"):
        return c.meta["task"]
    msgs = c.request.get("messages", [])
    text = next((m.get("content") for m in reversed(msgs) if m.get("role") == "user" and isinstance(m.get("content"), str)), "")
    lines = [l for l in text.splitlines() if l.strip()]
    instr = lines[-1] if lines else ""                       # instructions usually come last
    words = [w.strip(".,:;!?()[]\"'#$%") for w in instr.lower().split() if not re.search(r"\d", w)]   # "7-digit" goes whole
    words = [w for w in words if w][:4]
    return " ".join(words) or "other"


def length_bucket(c: Case) -> str:
    n = len(json.dumps(c.request.get("messages", "")))
    return "short (<2k chars)" if n < 2000 else "medium (2k-20k)" if n < 20000 else "long (>20k)"


# ---- buckets: length quartile x tool use x structured output ------------------------------
#
# A day of traffic is mostly the common path; migrations break in the tail (long contexts, the
# rare tool call, structured output). Buckets keep those cases in the sample and judge them apart.

def _size(c: Case) -> int:
    return len(json.dumps(c.request.get("messages", ""), ensure_ascii=False))


def uses_tools(c: Case) -> bool:
    return bool(c.request.get("tools")) or (c.output or "").lstrip().startswith('{"tool_calls"')


def structured(c: Case) -> bool:
    if c.request.get("response_format"):
        return True
    t = (c.output or "").strip()
    if t.startswith('{"tool_calls"'):
        return False                                  # a tool call, counted by uses_tools()
    if t.startswith("```"):
        t = t.strip("`").split("\n", 1)[-1]
    if not t[:1] in "{[":
        return False
    try:
        json.loads(t)
        return True
    except ValueError:
        return False


def length_edges(cases: list[Case]) -> list[int]:
    """Quartile boundaries (characters) of the request sizes in this set."""
    sizes = sorted(_size(c) for c in cases) or [0]
    return [sizes[min(len(sizes) - 1, int(len(sizes) * q))] for q in (0.25, 0.5, 0.75)]


def bucket(c: Case, edges: list[int]) -> str:
    n = _size(c)
    q = 1 + sum(n > e for e in edges)
    lo = 0 if q == 1 else edges[q - 2] + 1
    span = f"<= {edges[0]:,}" if q == 1 else f"> {edges[2]:,}" if q == 4 else f"{lo:,}-{edges[q - 1]:,}"
    name = f"length Q{q} ({span} chars)"
    if uses_tools(c):
        name += " + tools"
    if structured(c):
        name += " + structured"
    return name


def assign_buckets(cases: list[Case], edges: list[int] | None = None, source: str | None = None) -> list[int]:
    """Writes case.meta['bucket'] on every case, plus how many recorded cases share its bucket
    (meta['bucket_traffic'] out of meta['traffic_total']), so shares reflect real traffic even
    after sampling. Returns the length edges used."""
    source = (source or "fixed, origin unknown") if edges else f"computed from {len(cases):,} recorded requests"
    edges = list(edges) if edges else length_edges(cases)
    counts = defaultdict(int)
    for c in cases:
        c.meta["bucket"] = bucket(c, edges)
        counts[c.meta["bucket"]] += 1
    for c in cases:
        c.meta["bucket_traffic"], c.meta["traffic_total"] = counts[c.meta["bucket"]], len(cases)
        c.meta["length_edges"], c.meta["edges_source"] = edges, source
    return edges


def read_edges(spec: str) -> list[int]:
    """Length cutoffs to reuse: a previous JSON report (preferred), or "203,242,258"."""
    return read_edges_with_source(spec)[0]


def edges_fingerprint(edges, source, ran_at) -> str:
    """Short hash of the cutoffs, their origin and the report date. Not a security seal (anyone can
    recompute it): it catches a report whose cutoffs were edited by hand after it was saved."""
    import hashlib
    blob = json.dumps({"edges": [int(x) for x in edges], "source": source, "ran_at": ran_at}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def read_edges_with_source(spec: str) -> tuple[list[int], str]:
    """The cutoffs plus where they came from. A report carries its provenance (how many requests,
    when), so it travels with the numbers into the new report; typed numbers say so."""
    from pathlib import Path
    if Path(spec).exists():
        data = json.loads(Path(spec).read_text(encoding="utf-8"))
        edges = data.get("length_edges") if isinstance(data, dict) else None
        if not edges:
            raise ValueError(f"{spec} has no length_edges (reports from precut 0.1.5 or later have them)")
        origin = data.get("length_edges_source") or "origin not recorded"
        when = f", {data['ran_at']}" if data.get("ran_at") else ""
        stored = data.get("length_edges_fingerprint")
        if stored is None:
            return [int(x) for x in edges], (f"reused from {Path(spec).name}: {origin}{when} "
                                             "(no fingerprint: saved before 0.1.9, not verified)")
        if stored != edges_fingerprint(edges, data.get("length_edges_source"), data.get("ran_at")):
            import sys
            print(f"Warning: the cutoffs in {Path(spec).name} do not match its fingerprint: they were edited "
                  "after the report was saved, so their recorded origin no longer applies.", file=sys.stderr)
            return [int(x) for x in edges], (f"reused from {Path(spec).name}, EDITED after it was saved "
                                             "(fingerprint mismatch), origin unknown")
        return [int(x) for x in edges], f"reused from {Path(spec).name}: {origin}{when}"
    edges = [int(x.replace("_", "")) for x in spec.split(",")]
    if len(edges) != 3 or edges != sorted(edges):
        raise ValueError("--length-edges needs three increasing numbers, e.g. 203,242,258, or a previous JSON report")
    return edges, "typed by hand, origin unknown (pass a previous JSON report to keep its provenance)"


def edges_of(outcomes) -> tuple[list[int] | None, str | None]:
    for o in outcomes:
        if "length_edges" in o.case.meta:
            return o.case.meta["length_edges"], o.case.meta.get("edges_source")
    return None, None


def edges_line(outcomes) -> str | None:
    edges, source = edges_of(outcomes)
    if not edges:
        return None
    return (f"length cutoffs {edges[0]:,} / {edges[1]:,} / {edges[2]:,} chars ({source}); "
            "to compare a later run, pass this report's .json to --length-edges")


Z = 1.96          # 95% two-sided


def wilson(k: int, n: int, z: float = Z) -> tuple[float, float]:
    """95% range for a pass rate of k out of n (Wilson score interval). 40/40 gives about 91%-100%."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - h) / d), min(1.0, (c + h) / d)


def cases_needed(bar: float, rate: float = 1.0, limit: int = 10000) -> int | None:
    """Smallest number of cases at this pass rate whose range clears the bar (low end >= bar).
    rate 1.0: all clean, e.g. 35 for a 90% bar, 73 for 95%. None if the rate is at or below the bar."""
    if rate <= bar:
        return None
    for n in range(1, limit + 1):
        if wilson(round(rate * n), n)[0] >= bar:
            return n
    return None


def auto_per_bucket(gate: float) -> int:
    """Cases to keep per bucket so a bucket can clear the gate even with one miss
    (53 at 90%, 110 at 95%), never fewer than 40."""
    for n in range(2, 10000):
        if wilson(n - 1, n)[0] >= gate:
            return max(40, n)
    return 40


def clear_chance(n: int, true_rate: float, bar: float) -> float:
    """Chance that a bucket of n cases clears the bar (low end of its 95% range at or above it)
    when the model's real pass rate is true_rate. 53 cases at a real 98% clear 90% about 71% of the time."""
    if n <= 0:
        return 0.0
    k_min = next((k for k in range(n + 1) if wilson(k, n)[0] >= bar), None)
    if k_min is None:
        return 0.0
    q = 1 - true_rate
    return sum(math.comb(n, k) * true_rate ** k * q ** (n - k) for k in range(k_min, n + 1))


def size_for(bar: float, expect: float, buckets: int, target: float = 0.80, limit: int = 2000) -> int | None:
    """Cases per bucket so that a model whose real pass rate is `expect` clears the bar in every one of
    `buckets` buckets with chance `target` (about 100 per bucket for 4 buckets at 98% vs 90%).
    None when expect is not above the bar: no sample size can make that pass reliably."""
    if expect <= bar or buckets < 1:
        return None
    per = target ** (1 / buckets)
    for n in range(cases_needed(bar) or 1, limit + 1):
        if clear_chance(n, expect, bar) >= per:
            return n
    return None


def all_clear_chance(sizes: list[int], expect: float, bar: float) -> float:
    """Chance that every bucket clears, given each bucket's case count."""
    c = 1.0
    for n in sizes:
        c *= clear_chance(n, expect, bar)
    return c


def stratified(cases: list[Case], per_bucket: int = 40, total: int | None = None, seed: int = 7,
               edges: list[int] | None = None, source: str | None = None) -> list[Case]:
    """Up to per_bucket cases from each bucket (rare buckets keep all of theirs), then at most total,
    taken round-robin so every bucket stays represented. Buckets come from the whole recorded set;
    pass edges (e.g. from an earlier report) to keep the length cutoffs fixed across runs."""
    assign_buckets(cases, edges, source)
    groups = defaultdict(list)
    for c in cases:
        groups[c.meta["bucket"]].append(c)
    rnd = random.Random(seed)
    for v in groups.values():
        rnd.shuffle(v)
    if per_bucket:
        groups = {k: v[:per_bucket] for k, v in groups.items()}
    picked, i = [], 0
    cap = total or sum(len(v) for v in groups.values())
    while len(picked) < cap:
        added = False
        for k in sorted(groups):
            if i < len(groups[k]) and len(picked) < cap:
                picked.append(groups[k][i])
                added = True
        if not added:
            break
        i += 1
    return picked


def bucket_stats(outcomes, floor: int = 5, bar: float | None = None) -> list[dict]:
    """Per bucket: cases rehearsed, share of recorded traffic, pass rate with its 95% range, the worst
    examples, and (given a bar) where the bucket stands:
      thin      fewer than `floor` cases, nothing to say
      clears    the low end of the range is at or above the bar
      below     the pass rate itself is under the bar
      unproven  the pass rate is above the bar but the range still dips under it (too few cases)"""
    from .compare import RANK
    groups = defaultdict(list)
    for o in outcomes:
        groups[o.case.meta.get("bucket") or "all"].append(o)
    traffic = {k: os_[0].case.meta.get("bucket_traffic", len(os_)) for k, os_ in groups.items()}
    total = max((o.case.meta.get("traffic_total") or 0 for o in outcomes), default=0) or sum(traffic.values()) or 1
    out = []
    for k, os_ in sorted(groups.items()):
        failing = sorted((o for o in os_ if not o.passed),
                         key=lambda o: (-RANK.get(o.verdict, 0), o.judge_score if o.judge_score is not None else o.similarity))
        n, passed = len(os_), sum(o.passed for o in os_)
        lo, hi = wilson(passed, n)
        b = dict(bucket=k, cases=n, passed=passed, traffic=traffic[k], traffic_share=traffic[k] / total,
                 pass_rate=passed / n, low=lo, high=hi, thin=n < floor, worst=failing[:3])
        if bar is not None:
            rate = passed / n
            b["bar"] = bar
            b["status"] = ("thin" if n < floor else "clears" if lo >= bar else "below" if rate < bar else "unproven")
            b["cases_needed"] = cases_needed(bar, rate) if b["status"] == "unproven" else None
        out.append(b)
    return out


def pct(x: float, bar: float | None = None) -> str:
    """Whole percent, or one decimal when rounding would hide which side of the bar it is on (89.8%, not 90%)."""
    if bar is not None and round(x * 100) == round(bar * 100) and abs(x - bar) > 1e-9:
        return f"{x:.1%}"
    return f"{x:.0%}"


def range_text(b: dict) -> str:
    """'87%-99%' style; the low end gets a decimal if it sits just under the bar."""
    return f"{pct(b['low'], b.get('bar'))}-{pct(b['high'])}"


def status_text(b: dict) -> str:
    st = b.get("status")
    if st == "thin" or (st is None and b["thin"]):
        return "too few to judge"
    if st == "clears":
        return f"clears {b['bar']:.0%}"
    if st == "below":
        return f"below {b['bar']:.0%}"
    if st == "unproven":
        need = b.get("cases_needed")
        return "not proven" + (f", needs ~{need} cases" if need else "")
    return ""


def coverage(stats: list[dict]) -> dict:
    """How much recorded traffic was actually judged, and the pass rate weighted by real traffic.

    Sampling by bucket over-represents rare buckets on purpose, so the sample's raw pass rate is not
    what users would see; this re-weights each judged bucket by its share of recorded traffic.
    With a bar, also the share of traffic in buckets whose whole range clears it."""
    judged = [b for b in stats if not b["thin"]]
    j_share = sum(b["traffic_share"] for b in judged)
    thin = [b for b in stats if b["thin"]]
    c = dict(judged_share=j_share, unjudged_share=sum(b["traffic_share"] for b in thin), unjudged_buckets=len(thin),
             weighted_pass=(sum(b["pass_rate"] * b["traffic_share"] for b in judged) / j_share) if j_share else None)
    if stats and "status" in stats[0]:
        c["bar"] = stats[0]["bar"]
        c["proven_share"] = sum(b["traffic_share"] for b in stats if b["status"] == "clears")
    return c


def coverage_line(stats: list[dict]) -> str:
    c = coverage(stats)
    s = (f"pass rate weighted by real traffic {c['weighted_pass']:.0%}" if c["weighted_pass"] is not None
         else "no bucket has enough cases to judge")
    if c["unjudged_buckets"]:
        s += (f"; {c['unjudged_share']:.0%} of recorded traffic sits in {c['unjudged_buckets']} bucket(s) "
              f"too small to judge, so {c['judged_share']:.0%} was judged")
    if "proven_share" in c:
        s += f"; {c['proven_share']:.0%} of recorded traffic is in buckets shown to clear {c['bar']:.0%} (95% range)"
    return s


def golden(cases: list[Case], size: int = 300, seed: int = 11) -> list[Case]:
    """Stratified sample: every request type and length bucket represented, rare ones kept."""
    strata = defaultdict(list)
    for c in cases:
        strata[(category(c), length_bucket(c))].append(c)
    rnd = random.Random(seed)
    for v in strata.values():
        rnd.shuffle(v)
    picked, i = [], 0
    while len(picked) < min(size, len(cases)):          # round-robin across strata
        added = False
        for k in sorted(strata):
            if i < len(strata[k]) and len(picked) < size:
                picked.append(strata[k][i])
                added = True
        if not added:
            break
        i += 1
    return picked


def write_golden(cases: list[Case], path: str) -> tuple[Path, Path]:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps(dict(id=c.id, category=category(c), request=c.request, output=c.output,
                                    model=c.model, approved=False, note=""), ensure_ascii=False) + "\n")
    review = p.with_suffix(".review.md")
    lines = [f"# Golden set review ({len(cases)} cases)", "",
             "For someone other than the prompt's author. For each case, is today's answer correct?",
             f"Set `approved: true` (or write a corrected `output`) in {p.name}; "
             "`precut run --approved-only` then uses only reviewed cases.", ""]
    for c in cases:
        last = c.request.get("messages", [{}])[-1].get("content", "")
        lines += [f"## {c.id} ({category(c)})", "", "```", str(last)[:800], "```", "", "Answer today:", "",
                  "```", c.output[:800], "```", ""]
    review.write_text("\n".join(lines), encoding="utf-8")
    return p, review


def coverage_warnings(cases: list[Case]) -> list[str]:
    w = []
    if len(cases) < 200:
        w.append(f"only {len(cases)} cases: aim for 200-500 covering every request type, and about 100 per bucket "
                 "so a good model passes reliably")
    cats = defaultdict(int)
    for c in cases:
        cats[category(c)] += 1
    thin = [k for k, n in cats.items() if n < 5]
    if thin:
        w.append(f"{len(thin)} request type(s) with fewer than 5 cases: {', '.join(sorted(thin)[:4])}")
    return w


# ---- checks ----------------------------------------------------------------------------

def contract_check(spec: dict):
    """{"type": "json", "required": [...]} | {"type": "number"} | {"type": "label", "values": [...]}"""
    from .runtime import contract_ok

    def check(case, text):
        ok = contract_ok(text or "", spec)
        return (bool(ok), "" if ok else f"breaks the {spec.get('type')} contract")
    check.__name__ = f"contract:{spec.get('type')}"
    return check


def load_check(ref: str):
    """'module:function' or 'path/to/file.py:function'. f(case, text) -> bool or (bool, message)."""
    mod, _, fn = ref.rpartition(":")
    if mod.endswith(".py"):
        spec = importlib.util.spec_from_file_location("precut_user_checks", mod)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    else:
        m = importlib.import_module(mod)
    f = getattr(m, fn)

    def check(case, text):
        r = f(case, text)
        return r if isinstance(r, tuple) else (bool(r), "")
    check.__name__ = ref
    return check


def run_checks(checks, case, text) -> tuple[bool, list[str]]:
    msgs, ok = [], True
    for chk in checks or []:
        try:
            good, msg = chk(case, text)
        except Exception as e:
            good, msg = False, f"check raised {type(e).__name__}"
        if not good:
            ok = False
            msgs.append(f"{chk.__name__}: {msg}" if msg else chk.__name__)
    return ok, msgs


# ---- judge -----------------------------------------------------------------------------

FAMILIES = [("anthropic", r"claude"), ("openai", r"(^|/)(gpt|o\d|chatgpt)"), ("google", r"gemini|gemma"),
            ("meta", r"llama"), ("qwen", r"qwen"), ("deepseek", r"deepseek"), ("mistral", r"mistral|mixtral|ministral"),
            ("xai", r"grok"), ("moonshot", r"kimi"), ("zhipu", r"glm")]
JUDGES = ["claude-sonnet-5-5@anthropic", "gpt-5.4@openai", "gemini-3.5-flash@gemini",
          "Qwen/Qwen3-235B-A22B-Instruct-2507@nebius", "deepseek-ai/DeepSeek-V4-Pro@nebius"]

RUBRIC = """You compare an AI answer with a reference answer that was validated in production.
Score the candidate from 0 to 10 on each of: accuracy (same facts and values as the reference),
completeness (nothing important missing), format (same structure, so code reading it still works).
Then an overall score from 0 to 10. Reply with JSON only:
{"accuracy": n, "completeness": n, "format": n, "score": n, "reason": "one short sentence"}"""


def family(model_id: str) -> str:
    s = model_id.lower()
    return next((f for f, pat in FAMILIES if re.search(pat, s)), s.split("/")[0])


def pick_judge(exclude_models: list[str], preferred: str | None = None):
    """A judge from another model family than every model being compared, whose API key is set."""
    from .run import resolve
    banned = {family(m) for m in exclude_models}
    for spec in ([preferred] if preferred and preferred != "auto" else []) + JUDGES:
        try:
            t = resolve(spec)
        except ValueError:
            continue
        if family(t.model.api_id) in banned:
            continue
        if t.host and t.host.has_key():
            return t
    return None


def judge(t, case: Case, text: str) -> tuple[float | None, str]:
    from .run import call
    last = case.request.get("messages", [{}])[-1].get("content", "")
    prompt = (f"{RUBRIC}\n\nRequest:\n{str(last)[:6000]}\n\nReference answer:\n{case.output[:4000]}\n\n"
              f"Candidate answer:\n{(text or '')[:4000]}")
    r = call(t, {"messages": [{"role": "user", "content": prompt}], "max_tokens": 200, "temperature": 0})
    if "error" in r:
        return None, r["error"][:100]
    m = re.search(r"\{.*\}", r["text"], re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
        return max(0.0, min(1.0, float(d.get("score")) / 10)), str(d.get("reason", ""))[:200]
    except (TypeError, ValueError):
        return None, "judge reply unreadable"
