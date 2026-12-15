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
    words = re.sub(r"[\d#.,:;$%]+", " ", instr.lower()).split()[:4]
    return " ".join(words) or "other"


def length_bucket(c: Case) -> str:
    n = len(json.dumps(c.request.get("messages", "")))
    return "short (<2k chars)" if n < 2000 else "medium (2k-20k)" if n < 20000 else "long (>20k)"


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
    with p.open("w") as f:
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
    review.write_text("\n".join(lines))
    return p, review


def coverage_warnings(cases: list[Case]) -> list[str]:
    w = []
    if len(cases) < 200:
        w.append(f"only {len(cases)} cases: aim for 200-500 covering every request type")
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
