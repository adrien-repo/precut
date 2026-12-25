"""Turn a rehearsal into a decision: terminal summary, Markdown and a standalone HTML page."""
from __future__ import annotations

import html
import json
from pathlib import Path

from .run import RANK, verdict, worst


def _m(x):
    if x is None:
        return "-"
    return f"${x:,.2f}" if x >= 1 else f"${x:.6f}".rstrip("0") if x > 0 else "$0"


def rows(r: dict) -> list[dict]:
    out = []
    base_cost = r["baseline_cost_per_call"]
    vol = r["daily_volume"]
    for res in ([r["noise"]] if r["noise"] else []) + r["candidates"]:
        v, why = verdict(res, r["noise"], r.get("gate", 0.90), r.get("floor", 5)) if res.target.role != "baseline" else ("-", "how much today's model varies on its own")
        cpc = res.cost_per_call
        out.append(dict(
            pass_rate=res.pass_rate, newly_failing=res.newly_failing,
            input_ratio=getattr(res, "input_ratio", None),
            model=res.target.label, role=res.target.role, verdict=v, reason=why, n=len(res.outcomes),
            same=res.share("same"), close=res.share("close"), changed=res.share("changed"),
            format=res.share("format"), refusal=res.share("refusal"), error=res.share("error"),
            tokens_out=res.tokens_out_median, seconds=res.seconds_median, cost_per_call=cpc,
            cost_vs_today=(cpc / base_cost - 1) if cpc and base_cost else None,
            monthly=(cpc * vol * 30) if cpc and vol else None,
        ))
    return out


def breakdown(res, key) -> list[tuple[str, int, float, float]]:
    """(group, cases, share not passing, refusal share) per request type or length."""
    from collections import defaultdict
    g = defaultdict(list)
    for o in res.outcomes:
        g[key(o.case)].append(o)
    return sorted(((k, len(v), sum(not o.passed for o in v) / len(v), sum(o.verdict == "refusal" for o in v) / len(v))
                   for k, v in g.items()), key=lambda x: -x[2])


def text(r: dict) -> str:
    b = r["baseline"]
    head = [f"Rehearsal: {r['cases']} real requests"
            + (f", today's model {b.api_id} (retires {b.retires}, {b.days_left()} days)" if b and b.retires else
               f", today's model {b.api_id}" if b else "")]
    if r["daily_volume"]:
        head.append(f"Traffic: about {r['daily_volume']:,.0f} calls a day")
    from .harness import edges_line
    el = edges_line([o for res in r["candidates"] for o in res.outcomes[:1]])
    if el:
        head.append(el[0].upper() + el[1:])
    lines = head + [""]
    w = max(len(x["model"]) for x in rows(r))
    lines.append(f"  {'model':<{w}}  verdict  same/close  format  refusal  error  out tok  cost/call  vs today  per month")
    for x in rows(r):
        vs = f"{x['cost_vs_today']:+.0%}" if x["cost_vs_today"] is not None else "-"
        lines.append(f"  {x['model']:<{w}}  {x['verdict']:<7}  {x['same'] + x['close']:>9.0%}  {x['format']:>6.0%}"
                     f"  {x['refusal']:>7.0%}  {x['error']:>5.0%}  {x['tokens_out'] or 0:>7.0f}  {_m(x['cost_per_call']):>9}  {vs:>8}"
                     f"  {_m(x['monthly']) if x['monthly'] else '-':>9}")
    extra = [x for x in rows(r) if x["role"] != "baseline"]
    if r.get("judge") or r.get("checks"):
        how = []
        if r.get("judge"):
            how.append(f"judge {r['judge']}, pass at >= {r['threshold']:.2f}")
        if r.get("checks"):
            how.append("checks: " + ", ".join(r["checks"]))
        lines.append("Pass rates (" + "; ".join(how) + "):")
        for x in extra:
            nf = f", {x['newly_failing']} newly failing" if x["newly_failing"] else ""
            lines.append(f"  {x['model']:<{w}}  {x['pass_rate']:.0%}{nf}")
        lines.append("")
    drift = [x for x in extra if x["input_ratio"] and abs(x["input_ratio"] - 1) >= 0.1]
    for x in drift:
        lines.append(f"Tokenizer drift: {x['model']} counts the same prompts as {x['input_ratio']:.2f}x the input tokens.")
    from .harness import bucket_stats, category, coverage_line, status_text, range_text
    from .run import bucket_bar
    for res in r["candidates"]:
        v, why = verdict(res, r["noise"], r.get("gate", 0.90), r.get("floor", 5))
        lines.append(f"{res.target.label}: {v.upper()}: {why}")
        for o in worst(res, 3):
            if RANK[o.verdict] >= 2 or o.newly_failing or (o.judge_score is not None and not o.passed):
                extra_note = f" | judge {o.judge_score:.2f}: {o.judge_reason}" if o.judge_score is not None else ""
                checks = f" | {'; '.join(o.check_msgs)}" if o.check_msgs else ""
                lines.append(f"    [{o.verdict}] {o.note or ''}{checks}{extra_note}  case {o.case.id}")
        cats = [b for b in breakdown(res, category) if b[2] > 0]
        if len({category(o.case) for o in res.outcomes}) > 1 and cats:
            lines.append("    by request type: " + "; ".join(f"{k} {f:.0%} failing" + (f", {rf:.0%} refusals" if rf else "")
                                                       for k, n, f, rf in cats[:4]))
        bs = bucket_stats(res.outcomes, r.get("floor", 5), bucket_bar(res, r["noise"], r.get("gate", 0.90)))
        if len(bs) > 1 or any(b["thin"] for b in bs):
            lines.append("    buckets (share of recorded traffic, pass rate with its 95% range):")
            for b in bs:
                lines.append(f"      {b['bucket']:<44} {b['traffic_share']:>4.0%}  {b['cases']:>4} cases  {b['pass_rate']:>4.0%} pass"
                             f"  ({range_text(b)})  {status_text(b)}")
                for o in b["worst"][:2]:
                    lines.append(f"        worst: [{o.verdict}] {(o.note or '')[:70]}  case {o.case.id}")
            lines.append(f"    coverage: {coverage_line(bs)}")
    return "\n".join(lines)


def markdown(r: dict) -> str:
    b = r["baseline"]
    out = [f"# Rehearsal report ({r['ran_at']})", ""]
    head_start = len(out)
    if b:
        out.append(f"Today's model: **{b.api_id}** on {b.host}" + (f", retires **{b.retires}** ({b.days_left()} days)" if b.retires else ""))
    out.append(f"Real requests replayed: **{r['cases']}**" + (f" · traffic about {r['daily_volume']:,.0f} calls/day" if r["daily_volume"] else ""))
    from .harness import edges_line
    el = edges_line([o for res in r["candidates"] for o in res.outcomes[:1]])
    if el:
        out.append(el[0].upper() + el[1:])
    out[head_start:] = [x for line in out[head_start:] for x in (line, "")]   # one paragraph per header line
    if r.get("judge") or r.get("checks"):
        out.append("Pass criteria: " + "; ".join(([f"judge {r['judge']} (another model family), pass at >= {r['threshold']:.2f}"] if r.get("judge") else [])
                                                 + ([f"checks: {', '.join(r['checks'])}"] if r.get("checks") else [])))
    out += ["", "| model | verdict | pass rate | same or close | format breaks | refusals | errors | newly failing | input tokens vs today | output tokens | cost per call | vs today | per month |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in rows(r):
        out.append(f"| {x['model']} | {x['verdict']} | {x['pass_rate']:.0%} | {x['same'] + x['close']:.0%} | {x['format']:.0%} | {x['refusal']:.0%} | "
                   f"{x['error']:.0%} | {x['newly_failing']} | {'' if not x['input_ratio'] else format(x['input_ratio'], '.2f') + 'x'} | "
                   f"{x['tokens_out'] or 0:.0f} | {_m(x['cost_per_call'])} | "
                   f"{'' if x['cost_vs_today'] is None else format(x['cost_vs_today'], '+.0%')} | {_m(x['monthly'])} |")
    from .harness import bucket_stats, category, coverage_line, status_text, range_text
    from .run import bucket_bar
    for res in r["candidates"]:
        v, why = verdict(res, r["noise"], r.get("gate", 0.90), r.get("floor", 5))
        out += ["", f"## {res.target.label}: {v}", "", why, ""]
        b = breakdown(res, category)
        if len(b) > 1:
            out += ["**By request type**", "", "| group | cases | not passing | refusals |", "|---|---|---|---|"]
            out += [f"| {k} | {n} | {f:.0%} | {rf:.0%} |" for k, n, f, rf in b] + [""]
        bs = bucket_stats(res.outcomes, r.get("floor", 5), bucket_bar(res, r["noise"], r.get("gate", 0.90)))
        if len(bs) > 1 or any(x["thin"] for x in bs):
            out += ["**By bucket** (length quartile × tools × structured output)", "",
                    "| bucket | share of traffic | cases | pass | 95% range | note |", "|---|---|---|---|---|---|"]
            out += [f"| {x['bucket']} | {x['traffic_share']:.0%} | {x['cases']} | {x['pass_rate']:.0%} | {range_text(x)} | {status_text(x)} |" for x in bs]
            out += ["", f"Coverage: {coverage_line(bs)}.", ""]
            for x in bs:
                for o in x["worst"][:2]:
                    out += [f"*Worst in {x['bucket']}*: **{o.verdict}** {o.note or ''}", "",
                            f"- today: `{(o.case.output or '')[:200]}`", f"- candidate: `{(o.text or '')[:200]}`", ""]
        for o in worst(res, 5):
            if RANK[o.verdict] < 2 and not o.newly_failing:
                continue
            prompt = json.dumps(o.case.request.get("messages", [])[-1:], ensure_ascii=False)[:300]
            extra = (f" · judge {o.judge_score:.2f}: {o.judge_reason}" if o.judge_score is not None else "") + \
                    (f" · {'; '.join(o.check_msgs)}" if o.check_msgs else "") + (" · **newly failing**" if o.newly_failing else "")
            out += [f"**{o.verdict}**: {o.note}{extra}", "", f"- request: `{prompt}`",
                    f"- today: `{(o.case.output or '')[:300]}`", f"- candidate: `{(o.text or '')[:300]}`", ""]
    return "\n".join(out)


def html_report(r: dict) -> str:
    """A standalone page (no external assets) you can open or attach to a pull request."""
    e = html.escape
    b = r["baseline"]
    rs = rows(r)
    color = {"safe": "#1a7f37", "review": "#9a6700", "risky": "#cf222e", "-": "#59636e"}
    table = "".join(
        f"<tr><td>{e(x['model'])}</td><td><b style='color:{color[x['verdict']]}'>{e(x['verdict'])}</b></td>"
        f"<td>{x['pass_rate']:.0%}</td><td>{x['same'] + x['close']:.0%}</td><td>{x['format']:.0%}</td><td>{x['refusal']:.0%}</td><td>{x['error']:.0%}</td>"
        f"<td>{x['newly_failing']}</td><td>{'' if not x['input_ratio'] else format(x['input_ratio'], '.2f') + 'x'}</td>"
        f"<td>{x['tokens_out'] or 0:.0f}</td><td>{_m(x['cost_per_call'])}</td>"
        f"<td>{'' if x['cost_vs_today'] is None else format(x['cost_vs_today'], '+.0%')}</td><td>{_m(x['monthly'])}</td></tr>"
        for x in rs)
    blocks = []
    for res in r["candidates"]:
        v, why = verdict(res, r["noise"], r.get("gate", 0.90), r.get("floor", 5))
        ex = "".join(
            f"<div class='ex'><p><b>{e(o.verdict)}</b> {e(o.note or '')}"
            f"{e(' · judge ' + format(o.judge_score, '.2f') + ': ' + o.judge_reason) if o.judge_score is not None else ''}"
            f"{e(' · ' + '; '.join(o.check_msgs)) if o.check_msgs else ''}</p>"
            f"<p class='l'>request</p><pre>{e(json.dumps(o.case.request.get('messages', [])[-1:], ensure_ascii=False)[:600])}</pre>"
            f"<p class='l'>today</p><pre>{e((o.case.output or '')[:600])}</pre>"
            f"<p class='l'>candidate</p><pre>{e((o.text or '')[:600])}</pre></div>"
            for o in worst(res, 5) if RANK[o.verdict] >= 2 or o.newly_failing)
        from .harness import bucket_stats, status_text, range_text
        from .run import bucket_bar
        bs = bucket_stats(res.outcomes, r.get("floor", 5), bucket_bar(res, r["noise"], r.get("gate", 0.90)))
        btab = ""
        if len(bs) > 1 or any(x["thin"] for x in bs):
            from .harness import coverage_line
            btab = ("<p class='l'>by bucket (length quartile × tools × structured output)</p><table><tr><th>bucket</th><th>share of traffic</th><th>cases</th><th>pass</th><th>95% range</th><th>note</th><th>worst example</th></tr>"
                    + "".join(f"<tr><td>{e(x['bucket'])}</td><td>{x['traffic_share']:.0%}</td><td>{x['cases']}</td><td>{x['pass_rate']:.0%}</td>"
                              f"<td>{range_text(x)}</td><td>{e(status_text(x))}</td>"
                              f"<td>{e(((x['worst'][0].verdict + ': ' + (x['worst'][0].note or '') + ' → ' + (x['worst'][0].text or '')[:120]) if x['worst'] else ''))}</td></tr>"
                              for x in bs) + f"</table><p>Coverage: {e(coverage_line(bs))}.</p>")
        blocks.append(f"<h2>{e(res.target.label)} <span style='color:{color[v]}'>{e(v)}</span></h2><p>{e(why)}</p>{btab}{ex or '<p>No differences worth showing.</p>'}")
    title = f"Rehearsal: {b.api_id}" if b else "Rehearsal"
    from .harness import edges_line
    el = edges_line([o for res in r["candidates"] for o in res.outcomes[:1]])
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><style>
body{{font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;margin:0;color:#1f2328;background:#fff}}
main{{max-width:1100px;margin:0 auto;padding:28px 24px}} h1{{font-size:24px;margin:0 0 6px}} h2{{font-size:18px;margin:28px 0 6px;border-bottom:1px solid #d9dee3;padding-bottom:6px}}
.meta{{color:#59636e}} table{{border-collapse:collapse;width:100%;margin:16px 0;font-variant-numeric:tabular-nums}}
th,td{{border:1px solid #d9dee3;padding:6px 10px;text-align:right}} th:first-child,td:first-child{{text-align:left}} th{{background:#f6f7f8}}
pre{{background:#0d0f0e;color:#e6e4de;padding:10px;border-radius:6px;white-space:pre-wrap;margin:0 0 8px;font:12px ui-monospace,Menlo,monospace}}
.ex{{border:1px solid #d9dee3;border-radius:6px;padding:10px 14px;margin:10px 0}} .l{{margin:6px 0 2px;color:#59636e;font-size:12px}}
</style></head><body><main><h1>{e(title)}</h1>
<p class="meta">{r['cases']} real requests replayed on {r['ran_at']}{(', retires ' + e(b.retires) + f' ({b.days_left()} days)') if b and b.retires else ''}.
Generated by precut. Same or close: the answer matches today's. Format breaks: the shape changed (JSON, numbers, labels).</p>
{('<p class="meta">' + e(el[0].upper() + el[1:]) + '.</p>') if el else ''}
<table><tr><th>model</th><th>verdict</th><th>pass rate</th><th>same or close</th><th>format breaks</th><th>refusals</th><th>errors</th><th>newly failing</th><th>input tokens vs today</th><th>output tokens</th><th>cost per call</th><th>vs today</th><th>per month</th></tr>{table}</table>
{''.join(blocks)}</main></body></html>"""


def save(r: dict, out_dir: str = ".precut/reports") -> dict:
    p = Path(out_dir)
    p.mkdir(parents=True, exist_ok=True)
    stamp = r["ran_at"].replace(" ", "_").replace(":", "")
    files = {"md": p / f"rehearsal-{stamp}.md", "html": p / f"rehearsal-{stamp}.html", "json": p / f"rehearsal-{stamp}.json"}
    files["md"].write_text(markdown(r), encoding="utf-8")
    files["html"].write_text(html_report(r), encoding="utf-8")
    from .harness import bucket_stats
    from .harness import coverage
    from .run import bucket_bar
    stats = {res.target.label: bucket_stats(res.outcomes, r.get("floor", 5), bucket_bar(res, r["noise"], r.get("gate", 0.90))) for res in r["candidates"]}
    buckets = {k: [{f: v for f, v in b.items() if f != "worst"} | {"worst_cases": [o.case.id for o in b["worst"]]} for b in bs]
               for k, bs in stats.items()}
    from .harness import edges_fingerprint, edges_of
    edges, source = edges_of([o for res in r["candidates"] for o in res.outcomes])
    fp = edges_fingerprint(edges, source, r["ran_at"]) if edges else None
    files["json"].write_text(json.dumps({"ran_at": r["ran_at"], "models": rows(r), "length_edges": edges, "length_edges_source": source,
                                         "length_edges_fingerprint": fp,
                                         "buckets": buckets, "coverage": {k: coverage(bs) for k, bs in stats.items()}},
                                        indent=2, default=str), encoding="utf-8")
    return files
