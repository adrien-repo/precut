"""Operating a migration: plan, rollout (shadow, canary ramp, rollback, finish), monitor, reminders."""
from __future__ import annotations

import datetime as dt
import json
import statistics
import time
from collections import defaultdict
from pathlib import Path

# Canary ramp: (percent, minimum hours at this stage, maximum regression rate vs control)
RAMP = [(1, 2, 0.05), (5, 6, 0.03), (20, 24, 0.02), (50, 48, 0.02), (100, 0, None)]


# ---- config file helpers -----------------------------------------------------------------

def load_cfg(path="precut.json") -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_cfg(cfg: dict, path="precut.json"):
    Path(path).write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def _route(cfg, name):
    r = cfg.get("routes", {}).get(name)
    if r is None:
        raise KeyError(f"no route '{name}'")
    return r


# ---- live log -------------------------------------------------------------------------------

def read_log(path=".precut/live.jsonl", since: float = 0, route: str | None = None) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("ts", 0) >= since and (route is None or d.get("route") == route):
            out.append(d)
    return out


def _failed(d) -> bool:
    return d.get("event") == "error" or d.get("refusal") or d.get("contract_ok") is False


def _stats(rows):
    calls = [d for d in rows if d.get("event") in ("call", "error")]
    n = len(calls)
    if not n:
        return dict(calls=0)
    ok = [d for d in calls if d.get("event") == "call"]
    return dict(calls=n, failure=sum(_failed(d) for d in calls) / n,
                errors=sum(d.get("event") == "error" for d in calls) / n,
                refusals=sum(bool(d.get("refusal")) for d in calls) / n,
                contract_failures=sum(d.get("contract_ok") is False for d in calls) / n,
                fallbacks=sum(bool(d.get("fallback_used")) for d in ok) / max(len(ok), 1),
                tokens_out=statistics.mean([d.get("tokens_out", 0) for d in ok]) if ok else None,
                tokens_in=statistics.mean([d.get("tokens_in", 0) for d in ok]) if ok else None,
                latency_p50=statistics.median([d["seconds"] for d in ok if d.get("seconds")]) if ok else None)


# ---- rollout ----------------------------------------------------------------------------------

def rollout_status(cfg: dict, route="default", log=None) -> dict:
    r = _route(cfg, route)
    log = log or cfg.get("log", ".precut/live.jsonl")
    started = r.get("stage_started", 0)
    rows = read_log(log, since=started, route=route)
    control = _stats([d for d in rows if d.get("variant") == "control"])
    canary = _stats([d for d in rows if d.get("variant") == "canary"])
    shadow = [d for d in rows if d.get("event") == "shadow"]
    pct = float(r.get("canary_pct", 0))
    ramp = cfg.get("ramp") or [list(x) for x in RAMP]
    stage = next((i for i, s in enumerate(ramp) if abs(s[0] - pct) < 1e-9), None)
    hours = (time.time() - started) / 3600 if started else 0
    res = dict(mode=r.get("mode", "off"), canary_pct=pct, stage=stage, hours_in_stage=round(hours, 1),
               control=control, canary=canary, decision="-", reason="")
    if shadow:
        v = defaultdict(int)
        for d in shadow:
            v[d.get("verdict", "error")] += 1
        res["shadow"] = dict(n=len(shadow), **{k: round(c / len(shadow), 3) for k, c in v.items()})
    if r.get("mode") != "canary" or pct <= 0:
        res.update(decision="-", reason="no canary running")
        return res
    _, min_h, max_reg = ramp[stage] if stage is not None else (pct, 0, 0.02)
    if canary.get("calls", 0) == 0:
        res.update(decision="hold", reason="no canary traffic yet")
        return res
    reg = canary["failure"] - (control.get("failure") or 0)
    res["regression"] = round(reg, 4)
    if canary.get("tokens_out") and control.get("tokens_out"):
        res["token_ratio"] = round(canary["tokens_out"] / control["tokens_out"], 2)
    warn = []
    if res.get("token_ratio", 1) >= 1.5:
        warn.append(f"canary uses {res['token_ratio']}x the output tokens (cost and rate limits)")
    if canary.get("latency_p50") and control.get("latency_p50") and canary["latency_p50"] > 1.5 * control["latency_p50"]:
        warn.append(f"canary latency p50 {canary['latency_p50']:.2f}s vs {control['latency_p50']:.2f}s")
    if canary.get("fallbacks", 0) > 0.01:
        warn.append(f"{canary['fallbacks']:.1%} of canary calls fell back")
    res["warnings"] = warn
    if max_reg is not None and reg > max_reg:
        res.update(decision="rollback", reason=f"regression {reg:.1%} above the {max_reg:.0%} limit for this stage")
    elif hours < min_h:
        res.update(decision="hold", reason=f"{min_h - hours:.1f} more hour(s) at {pct:g}% before advancing")
    elif pct >= 100:
        res.update(decision="finish", reason="at 100% and healthy: make the candidate the primary")
    else:
        res.update(decision="advance", reason=f"healthy for {hours:.1f}h (regression {reg:+.1%})")
    return res


def set_mode(cfg, route, mode):
    r = _route(cfg, route)
    r["mode"] = mode
    if mode == "shadow":
        r["canary_pct"] = 0
    r["stage_started"] = time.time()
    return cfg


def start_canary(cfg, route="default"):
    r = _route(cfg, route)
    ramp = cfg.get("ramp") or [list(x) for x in RAMP]
    r.update(mode="canary", canary_pct=ramp[0][0], stage_started=time.time())
    r.setdefault("experiment_id", f"migration-{dt.date.today().isoformat()}")
    return cfg


def advance(cfg, route="default"):
    r = _route(cfg, route)
    ramp = cfg.get("ramp") or [list(x) for x in RAMP]
    pcts = [s[0] for s in ramp]
    cur = float(r.get("canary_pct", 0))
    nxt = next((p for p in pcts if p > cur), None)
    if nxt is None:
        raise ValueError("already at 100%: use `precut rollout finish`")
    r.update(canary_pct=nxt, stage_started=time.time())
    return cfg


def rollback(cfg, route="default"):
    r = _route(cfg, route)
    r.update(canary_pct=0, rolled_back_at=time.time(), stage_started=time.time())
    return cfg


def finish(cfg, route="default", keep_days=14):
    """Candidate becomes primary; the old model stays first fallback for `keep_days`."""
    r = _route(cfg, route)
    old, new = r["primary"], r["candidate"]
    r["primary"] = new
    r["fallbacks"] = [old] + [f for f in r.get("fallbacks", []) if f not in (old, new)]
    r.update(candidate=None, mode="off", canary_pct=0,
             keep_old_until=(dt.date.today() + dt.timedelta(days=keep_days)).isoformat(),
             migrated_at=time.time())
    return cfg


# ---- monitoring after the switch ----------------------------------------------------------------

def monitor(log=".precut/live.jsonl", days=30, route=None) -> dict:
    since = time.time() - days * 86400
    rows = [d for d in read_log(log, since=since, route=route) if d.get("event") in ("call", "error")]
    by_model, by_task = defaultdict(list), defaultdict(list)
    for d in rows:
        by_model[d.get("model")].append(d)
        by_task[(d.get("model"), d.get("task") or "-")].append(d)
    weeks = defaultdict(list)
    for d in rows:
        if d.get("event") == "call":
            weeks[(d.get("model"), int((d["ts"] - since) // (7 * 86400)))].append(d.get("tokens_out", 0))
    trend = {}
    for m in by_model:
        w = sorted((k[1], statistics.mean(v)) for k, v in weeks.items() if k[0] == m and v)
        if len(w) >= 2 and w[0][1]:
            trend[m] = round(w[-1][1] / w[0][1] - 1, 3)
    return dict(days=days, models={m: _stats(v) for m, v in by_model.items()},
                tasks={f"{m} | {t}": _stats(v) for (m, t), v in by_task.items()}, token_trend=trend)


# ---- planning --------------------------------------------------------------------------------------

PHASES = [
    (0, 14, "Baseline and discovery",
     ["Freeze a golden set from real traffic: `precut golden` (200-500 cases, all request types)",
      "Have someone other than the prompt author review it (the .review.md file)",
      "Rehearse the official successor and alternatives: `precut run -m MODEL -c successor -c ... --judge auto`",
      "List every failure and structural change from the report"]),
    (14, 28, "Prompt remediation",
     ["Per failure, decide: prompt fix or application fix",
      "Version new prompts per model in precut.json (`prompts`), review them in source control",
      "Re-run with `--prompt` to separate the prompt's effect from the model's"]),
    (28, 42, "Shadow mode",
     ["`precut rollout shadow`: the candidate answers live traffic in the background, never served",
      "`precut rollout status`: compare against production on real, rare inputs"]),
    (42, 49, "Canary",
     ["`precut rollout start`: 1% of users, stable per user",
      "Watch error rate, refusals, contract failures, tokens, latency: `precut rollout status`",
      "`precut rollout advance` through 5% / 20% / 50%; `precut rollout rollback` if a limit is crossed"]),
    (49, 56, "Full rollout",
     ["`precut rollout finish`: the candidate becomes primary, the old model stays as first fallback for 2 weeks",
      "`precut monitor --days 30`: refusals by request type, tokens per request, contract failures"]),
]


def plan(model_spec: str, retires: str | None, today: dt.date | None = None) -> tuple[str, list[tuple[str, str, str]]]:
    """Markdown plan + calendar events (date, title, description), anchored 60 days before retirement."""
    today = today or dt.date.today()
    end = dt.date.fromisoformat(retires[:10]) if retires else today + dt.timedelta(days=60)
    span = (end - today).days
    start = end - dt.timedelta(days=60)
    scale = 1.0
    note = ""
    if start < today:
        start, scale = today, max(span, 1) / 60
        note = (f"> **Only {span} days left.** The 60-day plan is compressed to fit; shadow and canary phases are "
                f"short, so keep the rollback ready.\n\n")
    lines = [f"# Migration plan: {model_spec}", "",
             f"Retirement: **{retires or 'not announced'}**" + (f" ({span} days from {today.isoformat()})" if retires else ""), "", note]
    events = []
    for a, b, title, steps in PHASES:
        d0 = start + dt.timedelta(days=round(a * scale))
        d1 = start + dt.timedelta(days=round(b * scale))
        lines += [f"## {d0.isoformat()} to {d1.isoformat()}: {title}", ""] + [f"- [ ] {s.replace('MODEL', model_spec)}" for s in steps] + [""]
        events.append((d0.isoformat(), f"{title}: {model_spec}", "; ".join(steps)))
    lines += ["## Before you start", "",
              "- [ ] Production pinned to a dated snapshot, not an alias (`precut status` flags aliases)",
              "- [ ] Model IDs in one place: precut.json, read by `precut.runtime.Client`",
              "- [ ] A fallback from another provider, with a different identifier",
              "- [ ] Rollback is a config edit (`precut rollout rollback`), not a deployment",
              "- [ ] Dashboards: `precut monitor` on the live log, before the canary starts",
              "- [ ] Budget engineering time for prompt changes, not just a model-string swap", ""]
    if retires:
        events.append((end.isoformat(), f"RETIREMENT: {model_spec}", "Requests to this model fail after today."))
    return "\n".join(lines), events


def ics(events: list[tuple[str, str, str]]) -> str:
    """Calendar file (all-day events, with a reminder 3 days before)."""
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//precut//EN"]
    for i, (date, title, desc) in enumerate(events):
        d = date.replace("-", "")
        out += ["BEGIN:VEVENT", f"UID:precut-{d}-{i}@precut", f"DTSTAMP:{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}",
                f"DTSTART;VALUE=DATE:{d}", f"SUMMARY:{title}", f"DESCRIPTION:{desc[:900]}",
                "BEGIN:VALARM", "TRIGGER:-P3D", "ACTION:DISPLAY", f"DESCRIPTION:{title}", "END:VALARM", "END:VEVENT"]
    return "\r\n".join(out + ["END:VCALENDAR"]) + "\r\n"


# ---- scaffolding -------------------------------------------------------------------------------------

WORKFLOW = """# Weekly: catch silent drift of today's model, and retirements coming up.
name: precut
on:
  schedule:
    - cron: "0 4 * * 1"          # Mondays 04:00 UTC
  workflow_dispatch:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: "3.12"}
      - run: pip install precut
      - name: Retirements within 60 days fail the build
        run: precut status --fail-within 60
      - name: Today's model still matches the golden set (gate 90%)
        if: hashFiles('.precut/golden.jsonl') != ''
        run: precut drift --cases .precut/golden.jsonl --approved-only --judge auto --gate 0.90
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
          NEBIUS_API_KEY: ${{ secrets.NEBIUS_API_KEY }}
"""


def init_config(rows: list[dict]) -> dict:
    """A starting precut.json from the models found in the code."""
    from .runtime import pinned_alternative
    routes = {}
    for x in rows:
        name = x["model"].replace("/", "-").replace(".", "-")
        primary = x["model"] + (f"@{x['host']}" if x.get("host") else "")
        pinned = pinned_alternative(primary) if x.get("days_left") is None or x["days_left"] >= 0 else None
        routes[name] = dict(primary=pinned or primary, fallbacks=[], candidate=x.get("successor"),
                            mode="off", canary_pct=0, experiment_id=f"{name}-migration", prompts={},
                            expect=None, retires=x.get("retires"))
    return {"routes": routes, "ramp": [list(s) for s in RAMP], "log": ".precut/live.jsonl", "log_text": False}
