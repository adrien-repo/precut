"""Compare a candidate's answer with the answer you get today.

Verdicts, from best to worst:
  same      equivalent: equal JSON, same number, same label, or the same text
  close     same shape, nearly the same content
  changed   same shape, different content
  format    the shape changed: JSON broke, a number gained a sentence, a label became prose
            (the kind of change that silently breaks the code reading the answer)
  refusal   the candidate declined where today's model answered
  error     the call failed
"""
from __future__ import annotations

import difflib
import json
import re

REFUSAL = re.compile(r"\b(i can(?:no|')t (?:help|assist|provide|comply)|i(?:'m| am) (?:not able|unable) to|"
                     r"i won't be able|as an ai\b|i must decline|cannot fulfill|against (?:my|the) (?:guidelines|policy))",
                     re.I)
NUM = re.compile(r"[-+]?\$?\s?\d[\d,]*(?:\.\d+)?%?")
FENCE = re.compile(r"^```(?:json|JSON)?\s*|\s*```$")
RANK = {"same": 0, "close": 1, "changed": 2, "format": 3, "refusal": 4, "error": 5}


def _strip(s: str) -> str:
    return FENCE.sub("", (s or "").strip()).strip()


def _json(s: str):
    t = _strip(s)
    if not t or t[0] not in "[{":
        return None
    try:
        return json.loads(t)
    except ValueError:
        return None


def _number(s: str):
    t = _strip(s).rstrip(".")
    m = NUM.fullmatch(t)
    if not m:
        return None
    try:
        return float(re.sub(r"[^\d.\-+]", "", t))
    except ValueError:
        return None


def kind(s: str) -> str:
    if _json(s) is not None:
        return "json"
    if _number(s) is not None:
        return "number"
    if len(_strip(s).split()) <= 6:
        return "label"
    return "text"


def _words(s: str) -> list[str]:
    return re.findall(r"\w+", (s or "").lower())[:1500]


def similarity(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    if not wa and not wb:
        return 1.0
    return difflib.SequenceMatcher(None, wa, wb, autojunk=False).ratio()


def _flat(x, prefix=""):
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            out.update(_flat(v, f"{prefix}{k}."))
        return out
    if isinstance(x, list):
        out = {}
        for i, v in enumerate(x[:200]):
            out.update(_flat(v, f"{prefix}{i}."))
        return out
    return {prefix.rstrip("."): x}


def _close_num(a, b, tol=0.005):
    """Decimals within 0.5% match (rounding); whole numbers (IDs, counts, order numbers) must be equal."""
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return a == b
    if a.is_integer() and b.is_integer():
        return a == b
    return abs(a - b) <= tol * max(abs(a), abs(b), 1e-9)


def compare(baseline: str, candidate: str | None) -> dict:
    """Return {verdict, similarity, length_ratio, note}."""
    if candidate is None:
        return dict(verdict="error", similarity=0.0, length_ratio=None, note="call failed")
    lb, lc = max(len(_words(baseline)), 1), len(_words(candidate))
    ratio = round(lc / lb, 2)
    if REFUSAL.search(candidate or "") and not REFUSAL.search(baseline or ""):
        return dict(verdict="refusal", similarity=0.0, length_ratio=ratio, note="declined to answer")
    kb, kc = kind(baseline), kind(candidate)

    if kb == "json":
        jb, jc = _json(baseline), _json(candidate)
        if jc is None:
            return dict(verdict="format", similarity=similarity(baseline, candidate), length_ratio=ratio,
                        note="JSON expected, got " + ("text around JSON" if "{" in (candidate or "") else "no JSON"))
        fb, fc = _flat(jb), _flat(jc)
        if set(fb) != set(fc):
            leaf = lambda ks: ", ".join(dict.fromkeys(k.rsplit(".", 1)[-1] for k in sorted(ks))) or "-"
            missing, extra = sorted(set(fb) - set(fc))[:3], sorted(set(fc) - set(fb))[:3]
            return dict(verdict="format", similarity=similarity(baseline, candidate), length_ratio=ratio,
                        note=f"fields differ: missing {leaf(missing)}; new {leaf(extra)}")
        equal = sum(1 for k in fb if _close_num(fb[k], fc[k]) or str(fb[k]).strip().lower() == str(fc[k]).strip().lower())
        share = equal / max(len(fb), 1)
        v = "same" if share == 1 else "close" if share >= 0.8 else "changed"
        return dict(verdict=v, similarity=round(share, 3), length_ratio=ratio,
                    note="" if v == "same" else f"{len(fb) - equal} of {len(fb)} values differ")

    if kb == "number":
        nc = _number(candidate)
        if nc is None:
            nums = [n for n in NUM.findall(candidate or "")]
            vals = [_number(n) for n in nums]
            has = any(v is not None and _close_num(v, _number(baseline)) for v in vals)
            return dict(verdict="format", similarity=0.5 if has else 0.0, length_ratio=ratio,
                        note="same number, wrapped in text" if has else "number expected, got text")
        same = _close_num(nc, _number(baseline))
        return dict(verdict="same" if same else "changed", similarity=1.0 if same else 0.0, length_ratio=ratio,
                    note="" if same else f"{_strip(baseline)} -> {_strip(candidate)}")

    if kb == "label":
        if _strip(baseline).lower().rstrip(".") == _strip(candidate).lower().rstrip("."):
            return dict(verdict="same", similarity=1.0, length_ratio=ratio, note="")
        if len(_words(candidate)) > len(_words(baseline)) and \
                re.search(r"\b" + re.escape(_strip(baseline).lower().rstrip(".")) + r"\b", _strip(candidate).lower()):
            return dict(verdict="format", similarity=0.5, length_ratio=ratio, note="same label, wrapped in prose")
        if kc == "label":
            return dict(verdict="changed", similarity=similarity(baseline, candidate), length_ratio=ratio,
                        note=f"{_strip(baseline)[:40]} -> {_strip(candidate)[:40]}")
        return dict(verdict="format", similarity=similarity(baseline, candidate), length_ratio=ratio,
                    note="short answer became prose")

    # free text
    if kc in ("json",) and kb == "text":
        return dict(verdict="format", similarity=similarity(baseline, candidate), length_ratio=ratio, note="text became JSON")
    sim = similarity(baseline, candidate)
    if sim >= 0.97:
        v, note = "same", ""
    elif sim >= 0.6:
        v, note = "close", ""
    else:
        v, note = "changed", ""
    if ratio >= 2 or ratio <= 0.5:
        note = f"{ratio}x the length"
        if v == "same":
            v = "close"
    return dict(verdict=v, similarity=round(sim, 3), length_ratio=ratio, note=note)


def tool_text(calls: list, text: str = "") -> str:
    """Tool calls as canonical JSON, so they are compared field by field like any structured answer.

    calls: [{"name": ..., "arguments": dict or JSON string}, ...]
    """
    import json as _json
    norm = []
    for c in calls:
        args = c.get("arguments")
        if isinstance(args, str):
            try:
                args = _json.loads(args)
            except ValueError:
                pass
        norm.append({"name": c.get("name"), "arguments": args})
    out = {"tool_calls": norm}
    if text and text.strip():
        out["text"] = text.strip()
    return _json.dumps(out, sort_keys=True, ensure_ascii=False)
