"""PreCut command line. `precut help` lists every command; `precut help COMMAND` shows its options."""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import sys

from . import catalog


# One list of commands feeds `precut help`, `precut --help` and the "All commands" section of the docs.
COMMANDS = [
    ("Try it", [
        ("demo", "precut demo", "record and rehearse on stand-in models: no API key, no cost"),
    ]),
    ("Know what retires", [
        ("status", "precut status [PATH] [--fail-within 60] [--ics FILE]",
         "models in your code: retirements, successors, unknown names, pinning"),
        ("calendar", "precut calendar [--days 90] [--search NAME] [--hosts openai anthropic]",
         "upcoming retirements; a name search also shows models already retired"),
        ("plan", "precut plan MODEL [--ics FILE]", "a dated migration plan working back from the shut-off date"),
    ]),
    ("Record and prepare", [
        ("init", "precut init [PATH]", "create precut.json (one routing table) and a weekly CI check"),
        ("golden", "precut golden [--size 300]", "turn recordings into a balanced test set for someone to review"),
    ]),
    ("Rehearse", [
        ("run", "precut run -m MODEL -c successor -c MODEL@HOST [--judge auto] [--prompt FILE]",
         "replay real requests on candidates: verdicts by bucket, cost per month"),
        ("drift", "precut drift -m MODEL --cases golden.jsonl [--gate 0.90]",
         "today's model against its own reference answers (CI)"),
        ("export", "precut export -m MODEL -c successor --out promptfooconfig.yaml",
         "write a promptfoo config from your recorded requests"),
    ]),
    ("Switch", [
        ("rollout", "precut rollout ACTION [--route NAME]",
         "ACTION: shadow, start, status, advance, rollback or finish"),
        ("swap", "precut swap OLD NEW[@host] [PATH] [--write]", "change a model name across code that names it directly"),
        ("monitor", "precut monitor [--days 30]", "after the switch: refusals, contract failures, tokens, latency"),
    ]),
    ("Maintenance", [
        ("update", "precut update", "refresh the model catalog (otherwise refreshed once a day)"),
        ("site", "precut site OUTDIR", "build the single-file demo page"),
        ("help", "precut help [COMMAND]", "this list, or the options of one command"),
    ]),
]

RECORD_NOTE = "Recording is one line in your app, not a command: import precut.record"


def commands_text() -> str:
    out = ["PreCut: cut over before your model is cut off.", ""]
    for group, cmds in COMMANDS:
        out.append(group)
        for _, ex, desc in cmds:
            out += [f"  {ex}", f"      {desc}"]
        out.append("")
    out += [RECORD_NOTE, "Options of one command: precut help COMMAND (or precut COMMAND --help)."]
    return "\n".join(out)


def commands_markdown() -> str:
    pipe = "\\|"
    rows = ["| command | what it does |", "|---|---|"]
    for group, cmds in COMMANDS:
        rows.append(f"| **{group}** | |")
        rows += ["| `" + ex.replace("|", pipe) + f"` | {desc} |" for _, ex, desc in cmds]
    return "\n".join(rows)


def _when(d):
    return "-" if d is None else (f"{d}d" if d > 0 else "today" if d == 0 else f"RETIRED {-d}d ago")


def _add_rehearsal_args(r):
    r.add_argument("--model", "-m", help="today's model (default: the most recorded one)")
    r.add_argument("--candidate", "-c", action="append", default=[], help="'successor', 'model', or 'model@host' (repeatable)")
    r.add_argument("--cases", default=".precut/recordings.jsonl", help="recordings, golden set, or your own JSONL/CSV")
    r.add_argument("--approved-only", action="store_true", help="only golden cases marked approved")
    r.add_argument("--samples", type=int, default=None,
                   help="at most this many cases in total (default: no cap beyond the per-bucket size)")
    r.add_argument("--per-bucket", type=int, default=None,
                   help="cases kept per bucket (length quartile x tools x structured output); rare buckets keep all; 0 = no cap. "
                        "Default: sized so a model that is really --expect-rate good clears every bucket about 8 runs in 10")
    r.add_argument("--expect-rate", type=float, default=0.98,
                   help="pass rate you expect from a good replacement; buckets are sized for it (default 0.98, must be above --gate)")
    r.add_argument("--bucket-floor", type=int, default=5, help="a bucket with fewer cases cannot pass as safe")
    r.add_argument("--length-edges", help="reuse length cutoffs so runs stay comparable: a previous JSON report (keeps where they came from) or '203,242,258'")
    r.add_argument("--noise", type=int, default=30, help="re-run today's model on N cases (0 = skip)")
    r.add_argument("--judge", help="'auto' (another model family than those compared) or MODEL@HOST")
    r.add_argument("--threshold", type=float, default=0.85, help="judge score needed to pass (0-1)")
    r.add_argument("--gate", type=float, default=0.90, help="pass rate needed; below it the command exits with 2")
    r.add_argument("--expect", help='output contract: json:field1,field2 | number | label:a,b,c')
    r.add_argument("--check", action="append", default=[], help="your check: module:function or file.py:function")
    r.add_argument("--prompt", help="also test a new system prompt (file), to separate prompt and model effects")
    r.add_argument("--concurrency", type=int, default=4)
    r.add_argument("--max-spend", type=float, default=5.0, help="ask before a rehearsal estimated above $N")
    r.add_argument("--volume", type=float, help="your calls per day, for monthly costs")
    r.add_argument("-y", "--yes", action="store_true")
    r.add_argument("--out", default=".precut/reports")


def _expect(s):
    if not s:
        return None
    kind, _, rest = s.partition(":")
    if kind == "json":
        return {"type": "json", "required": [x for x in rest.split(",") if x]}
    if kind == "label":
        return {"type": "label", "values": [x for x in rest.split(",") if x]}
    return {"type": kind}


def main(argv=None):
    p = argparse.ArgumentParser(prog="precut", description=commands_text(), formatter_class=argparse.RawDescriptionHelpFormatter,
                                usage="precut COMMAND [options]   (precut help lists them all)")
    sub = p.add_subparsers(dest="cmd", metavar="COMMAND", prog="precut")

    dm = sub.add_parser("demo", help="try record + rehearse on stand-in models: no API key, no cost")
    dm.add_argument("--dir", default="precut_demo", help="folder for the demo recordings and reports")

    s = sub.add_parser("status", help="models in your code: retirements, pinning, fallbacks")
    s.add_argument("path", nargs="?", default=".", help="project folder or file to scan (default: here)")
    s.add_argument("--recordings", default=".precut/recordings.jsonl", help="recordings to summarise")
    s.add_argument("--config", default="precut.json", help="routing table to check")
    s.add_argument("--fail-within", type=int, help="exit 1 if a model you use retires within N days (CI)")
    s.add_argument("--ics", help="write retirement reminders to this calendar file")

    c = sub.add_parser("calendar", help="upcoming retirements")
    c.add_argument("--days", type=int, default=90, help="how far ahead to look (default 90)")
    c.add_argument("--hosts", nargs="*", help="only these hosts, e.g. openai anthropic")
    c.add_argument("--search", help="part of a model name; also shows models already retired")

    pl = sub.add_parser("plan", help="dated 60-day migration plan")
    pl.add_argument("model", help="the model you use today")
    pl.add_argument("--out", default="MIGRATION.md", help="where to write the plan")
    pl.add_argument("--ics", help="also write calendar reminders to this file")

    i = sub.add_parser("init", help="create precut.json and a weekly CI workflow")
    i.add_argument("path", nargs="?", default=".", help="project folder (default: here)")
    i.add_argument("--force", action="store_true", help="overwrite an existing precut.json")

    g = sub.add_parser("golden", help="freeze a golden set from recordings, for review")
    g.add_argument("--cases", default=".precut/recordings.jsonl", help="recordings to sample from")
    g.add_argument("--model", "-m", help="only requests to this model")
    g.add_argument("--size", type=int, default=300, help="number of cases (default 300)")
    g.add_argument("--out", default=".precut/golden.jsonl", help="where to write the set and its review file")

    r = sub.add_parser("run", help="rehearse a swap on your real requests")
    _add_rehearsal_args(r)
    d = sub.add_parser("drift", help="today's model against its own reference answers")
    _add_rehearsal_args(d)
    e = sub.add_parser("export", help="promptfoo config from your recorded requests")
    _add_rehearsal_args(e)
    e.set_defaults(out="promptfooconfig.yaml")

    ro = sub.add_parser("rollout", help="shadow, canary ramp, rollback, finish")
    ro.add_argument("action", choices=["shadow", "start", "status", "advance", "rollback", "finish"], help="shadow, start, status, advance, rollback or finish")
    ro.add_argument("--route", default="default", help="route name in precut.json")
    ro.add_argument("--config", default="precut.json", help="routing table")
    ro.add_argument("--force", action="store_true", help="advance even if the stage is not ready")

    mo = sub.add_parser("monitor", help="after the switch: refusals, contracts, tokens, latency")
    mo.add_argument("--days", type=int, default=30, help="period to summarise (default 30)")
    mo.add_argument("--log", default=".precut/live.jsonl", help="live log written by the runtime client")
    mo.add_argument("--route", help="only this route")

    w = sub.add_parser("swap", help="change a model name across your code")
    w.add_argument("old", help="model name to replace")
    w.add_argument("new", help="new model, optionally model@host")
    w.add_argument("path", nargs="?", default=".", help="project folder (default: here)")
    w.add_argument("--write", action="store_true", help="apply the changes (default: show the diff only)")

    t = sub.add_parser("site", help="build the single-file demo page")
    t.add_argument("outdir", help="folder to write index.html into")
    sub.add_parser("update", help="refresh the model catalog")
    h = sub.add_parser("help", help="list every command, or the options of one")
    h.add_argument("command", nargs="?")

    a = p.parse_args(argv)
    if a.cmd in (None, "help"):
        name = getattr(a, "command", None)
        if name:
            if name not in sub.choices or name == "help":
                print(f"Unknown command: {name}\n")
                print(commands_text())
                return 2
            sub.choices[name].print_help()
            return 0
        print(commands_text())
        return 0
    for stream in (sys.stdout, sys.stderr):   # never crash on a console that cannot show a character
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        return globals()["cmd_" + a.cmd](a) or 0
    except BrokenPipeError:           # output piped into `head` or similar: stop quietly
        import os
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


# ---- know ------------------------------------------------------------------------------------------

def cmd_update(a):
    catalog.load.cache_clear()
    n = catalog.load(refresh=True)
    print(f"{len(n):,} models loaded; {sum(1 for m in n.values() if m.retires):,} with a retirement date.")


def cmd_demo(a):
    from . import demo
    demo.run(a.dir)


def cmd_status(a):
    from pathlib import Path
    from . import cases as C, ops
    from .runtime import check_route, is_pinned, pinned_alternative
    from .scan import TooBig, scan_all, status, unknown_rows
    try:
        hits, unknown = scan_all(a.path)
    except TooBig:
        print(f"Stopped: {Path(a.path).resolve()} holds more than 20,000 code files, so it is probably not a single project.\n"
              "Run `precut status` inside your project folder, or pass it: precut status path/to/project", file=sys.stderr)
        return 2
    rows, unk = status(hits), unknown_rows(unknown)
    rec = C.models_in(a.recordings)
    if not rows and not rec and not unk:
        print("No model names found in this code.")
        return
    if rows:   # columns sized to their content, so the table fits a normal terminal
        wm = min(max(len("model"), *(len(x["model"]) for x in rows)), 44)
        wi = max(len("in"), *(len(_when(x["days_left"])) for x in rows))
        ws = min(max(len("official successor"), *(len(x["successor"] or "-") for x in rows)), 40)
        print(f"  {'model':<{wm}}  {'retires':<10}  {'in':<{wi}}  {'official successor':<{ws}}  {'price':>5}  where")
        for x in rows:
            print(f"  {x['model'][:wm]:<{wm}}  {x['retires'] or '-':<10}  {_when(x['days_left']):<{wi}}  "
                  f"{(x['successor'] or '-')[:ws]:<{ws}}  {x['price_change'] or '':>5}  {x['where']}")
    if unk:
        print("\nNot in catalog, may already be retired (check with the provider):")
        wu = min(max(len(x["model"]) for x in unk), 52)
        for x in unk:
            print(f"  {x['model'][:wu]:<{wu}}  {x['where']}")
    if rec:
        print("\nRecorded calls (your rehearsal set): " + ", ".join(f"{k} ({v})" for k, v in rec.items()))
    advice = []
    for x in rows:
        if x["days_left"] is not None and x["days_left"] < 0:
            advice.append(f"{x['model']} is listed as retired since {x['retires']}. Calls may already fail or be redirected.")
        if not is_pinned(x["model"]):
            alt = pinned_alternative(x["model"] + "@" + x["host"])
            advice.append(f"{x['model']} is an alias: its weights can change without notice. "
                          + (f"Pin a dated snapshot, e.g. '{alt.split('@')[0]}'." if alt else "Pin a dated snapshot if the provider offers one."))
        files = {h.file for h in hits if h.model.id == x["catalog_id"]}
        if len(files) > 1:
            advice.append(f"{x['model']} is hard-coded in {len(files)} files: keep model IDs in one place (precut.json, `precut init`).")
    if Path(a.config).exists():
        for name, r in json.loads(Path(a.config).read_text(encoding="utf-8")).get("routes", {}).items():
            advice += [w for w in check_route(name, r) if "retires" not in w]
    elif rows:
        advice.append("No precut.json: no central routing table, fallback or rollback switch yet (`precut init`).")
    if advice:
        print("\nChecks:")
        for x in dict.fromkeys(advice):
            print(f"  ! {x}")
    soon = [x for x in rows if x["days_left"] is not None and 0 <= x["days_left"] <= 90]
    if soon:
        x = soon[0]
        print(f"\nNext: rehearse {x['model']} before it retires:\n  precut plan {x['model']}\n  precut run -m {x['model']} -c successor")
    if a.ics:
        ev = [(x["retires"], f"RETIREMENT: {x['model']}", f"Official successor: {x['successor'] or 'none listed'}")
              for x in rows if x["retires"]]
        Path(a.ics).write_text(ops.ics(ev), encoding="utf-8")
        print(f"\nWrote {len(ev)} reminder(s) to {a.ics} (alerts 3 days before).")
    if a.fail_within is not None:
        bad = [x for x in rows if x["days_left"] is not None and x["days_left"] <= a.fail_within]
        if bad:
            print(f"\nFAIL: {len(bad)} model(s) retire within {a.fail_within} days.")
            return 1


def cmd_calendar(a):
    rows = catalog.upcoming(a.days, a.hosts)
    if a.search:
        q = a.search.lower()
        rows = [m for m in rows if q in m.id.lower()]
        # a name search also shows models that already retired, so nobody reads "nothing" as "safe"
        gone = sorted((m for m in catalog.load().values() if q in m.id.lower() and m.retires
                       and m.days_left() is not None and m.days_left() < 0
                       and (not a.hosts or m.host in a.hosts)), key=lambda m: m.retires)
        for m in gone:
            s = catalog.successor_of(m)
            print(f"  {m.retires}  RETIRED {-m.days_left()}d ago  {m.id[:50]:<50} -> {s.id if s else '(no successor listed)'}")
        if not rows and not gone and not any(q in m.id.lower() for m in catalog.load().values()):
            from .scan import model_shaped
            print(f"'{a.search}' is not in the catalog." + (" It may already be retired: check with the provider."
                                                          if model_shaped(a.search) else ""))
            return
    for m in rows:
        s = catalog.successor_of(m)
        print(f"  {m.retires}  {_when(m.days_left()):>6}  {m.id[:58]:<58} -> {s.id if s else '(no successor listed)'}")
    print(f"\n{len(rows)} retirements in the next {a.days} days.")


def cmd_plan(a):
    from pathlib import Path
    from . import ops
    m = catalog.find(a.model.partition("@")[0], a.model.partition("@")[2] or None)
    date = catalog.retirement(m)[0] if m else None
    md, events = ops.plan(a.model, date)
    Path(a.out).write_text(md, encoding="utf-8")
    print(md)
    print(f"\nWrote {a.out}")
    if a.ics:
        Path(a.ics).write_text(ops.ics(events), encoding="utf-8")
        print(f"Wrote {len(events)} calendar event(s) to {a.ics}")


# ---- prepare --------------------------------------------------------------------------------------

def cmd_init(a):
    from pathlib import Path
    from . import ops
    from .scan import scan, status
    cfg = Path("precut.json")
    if cfg.exists() and not a.force:
        sys.exit("precut.json exists (use --force to overwrite).")
    data = ops.init_config(status(scan(a.path)))
    ops.save_cfg(data)
    wf = Path(".github/workflows/precut.yml")
    wf.parent.mkdir(parents=True, exist_ok=True)
    if not wf.exists() or a.force:
        wf.write_text(ops.WORKFLOW, encoding="utf-8")
    print(f"Wrote precut.json ({len(data['routes'])} route(s)) and {wf}.")
    print("Next: add a fallback from another provider to each route, then in your code:\n"
          "  from precut.runtime import Client\n  llm = Client()\n  reply = llm.chat(messages, user_id=user.id, route=...)")


def cmd_golden(a):
    from . import cases as C, harness
    cs = C.load(a.cases, model=a.model)
    picked = harness.golden(cs, a.size)
    path, review = harness.write_golden(picked, a.out)
    cats = {harness.category(c) for c in picked}
    print(f"Wrote {path}: {len(picked)} cases across {len(cats)} request type(s), from {len(cs)} recorded.")
    print(f"Review: {review} (someone other than the prompt author), then set approved: true.")
    for w in harness.coverage_warnings(picked):
        print(f"  ! {w}")


# ---- rehearse ------------------------------------------------------------------------------------

def _prepare(a, drift=False):
    from . import cases as C, harness
    from .run import Target, resolve
    model = a.model
    if not model:
        rec = C.models_in(a.cases)
        if not rec:
            sys.exit("Say which model you use today: --model NAME")
        model = max(rec, key=rec.get)
    base = catalog.find(model.partition("@")[0], model.partition("@")[2] or None)
    allc = C.load(a.cases, model=None if a.approved_only else model, approved_only=a.approved_only)
    if not allc:
        sys.exit(f"No cases for {model} in {a.cases}" + (" marked approved." if a.approved_only else "."))
    try:
        edges, source = harness.read_edges_with_source(a.length_edges) if getattr(a, "length_edges", None) else (None, None)
    except (ValueError, OSError) as err:
        sys.exit(str(err))
    per_bucket = getattr(a, "per_bucket", None)
    gate = getattr(a, "gate", 0.90)
    expect = getattr(a, "expect_rate", 0.98)
    floor = getattr(a, "bucket_floor", 5)
    if expect <= gate:
        sys.exit(f"--expect-rate ({expect:.0%}) must be above --gate ({gate:.0%}): a model that is only {expect:.0%} good "
                 f"cannot reliably show it clears {gate:.0%}, however many cases are run.")
    harness.assign_buckets(allc, edges, source)
    recorded = defaultdict(int)
    for c in allc:
        recorded[c.meta["bucket"]] += 1
    judged = sorted(k for k, v in recorded.items() if v >= floor)
    if per_bucket is None:
        per_bucket = harness.size_for(gate, expect, max(1, len(judged))) or harness.auto_per_bucket(gate)
    cs = harness.stratified(allc, per_bucket=per_bucket, total=a.samples, edges=edges, source=source)
    nb = len({c.meta["bucket"] for c in cs})
    print(f"Sample: {len(cs)} of {len(allc)} recorded requests, across {nb} bucket(s) "
          f"(length quartile x tools x structured output; up to {per_bucket or 'all'} per bucket, rare buckets kept whole).")
    if per_bucket and judged:
        picked = defaultdict(int)
        for c in cs:
            picked[c.meta["bucket"]] += 1
        chance = harness.all_clear_chance([picked[k] for k in judged], expect, gate)
        print(f"A bucket passes only if the low end of its 95% range clears {gate:.0%}. With these sizes, a model that is "
              f"really {expect:.0%} good clears all {len(judged)} bucket(s) "
              + ("less than 1% of the time." if chance < 0.005 else f"about {chance:.0%} of the time."))
        short = [k for k in judged if picked[k] < per_bucket]
        if short:
            capped = bool(a.samples) and sum(min(v, per_bucket) for v in recorded.values()) > a.samples
            why = "--samples caps the total" if capped else "fewer requests were recorded there"
            print(f"  {len(short)} bucket(s) hold fewer than {per_bucket} cases ({why}), so expect them to come back "
                  "not proven: " + ", ".join(f"{k} ({picked[k]})" for k in short[:3]))
    if drift:
        if not base:
            sys.exit(f"Unknown model {model}")
        targets = [Target(base, f"{base.api_id} (today's model, vs its reference answers)", "drift")]
    else:
        targets = []
        for sp in a.candidate or ["successor"]:
            try:
                targets.append(resolve(sp, base))
            except ValueError as err:
                print(f"skipping {sp}: {err}")
        if a.prompt:
            from pathlib import Path
            text = Path(a.prompt).read_text(encoding="utf-8")
            targets += [Target(t.model, t.label + " + new prompt", t.role, text) for t in list(targets)]
            if base:
                targets.append(Target(base, f"{base.api_id} (today's model) + new prompt", "candidate", text))
    if not targets:
        sys.exit("No candidates to rehearse.")
    checks = []
    if a.expect:
        checks.append(harness.contract_check(_expect(a.expect)))
    checks += [harness.load_check(x) for x in a.check]
    judge = None
    if a.judge:
        judge = harness.pick_judge([model] + [t.model.api_id for t in targets], a.judge)
        if judge is None:
            sys.exit("No judge available from another model family: set an API key for one (e.g. ANTHROPIC_API_KEY).")
    for w in harness.coverage_warnings(cs):
        print(f"  ! {w}")
    return model, base, cs, targets, checks, judge


def _execute(a, drift=False):
    from .report import save, text
    from .run import Target, estimate_spend, rehearse
    model, base, cs, targets, checks, judge = _prepare(a, drift)
    extra = ([Target(base, "noise")] if base and a.noise and not drift else []) + ([judge] if judge else [])
    est = estimate_spend(cs, targets + extra)
    print(f"Rehearsing {len(cs)} real requests of {model} on {len(targets)} target(s)"
          + (f", judged by {judge.label}" if judge else "") + f"; estimated spend up to ${est:.2f}.")
    if est > a.max_spend and not a.yes:
        if not sys.stdin.isatty() or input(f"Above ${a.max_spend:.2f}. Continue? [y/N] ").strip().lower() != "y":
            sys.exit("Stopped. Lower --samples or raise --max-spend.")
    res = rehearse(cs, base, targets, noise_floor=0 if drift else a.noise, concurrency=a.concurrency, volume=a.volume,
                   checks=checks, judge=judge, threshold=a.threshold,
                   progress=lambda d_, n: print(f"\r  {d_}/{n} calls", end="", file=sys.stderr))
    print(file=sys.stderr)
    res["gate"], res["floor"] = a.gate, a.bucket_floor
    print(text(res))
    files = save(res, a.out)
    print(f"\nReport: {files['html']}  (also .md and .json)")
    print(f"To compare a later run on the same buckets: --length-edges {files['json']}")
    best = max(res["candidates"], key=lambda r_: r_.pass_rate)
    if best.pass_rate < a.gate:
        print(f"\nGATE: best pass rate {best.pass_rate:.0%} is below {a.gate:.0%}.")
        return 2


def cmd_run(a):
    return _execute(a)


def cmd_drift(a):
    return _execute(a, drift=True)


def cmd_export(a):
    from .export import promptfoo_config
    model, base, cs, targets, checks, judge = _prepare(a)
    open(a.out, "w", encoding="utf-8").write(promptfoo_config(cs, targets, f"rehearsal of {model}"))
    print(f"Wrote {a.out}: {len(cs)} real requests x {len(targets)} candidates. Run: npx promptfoo@latest eval -c {a.out}")


# ---- switch ---------------------------------------------------------------------------------------

def cmd_rollout(a):
    from . import ops
    cfg = ops.load_cfg(a.config)
    if a.action == "status":
        s = ops.rollout_status(cfg, a.route)
        print(f"route {a.route}: mode {s['mode']}, canary {s['canary_pct']:g}%, {s['hours_in_stage']}h in this stage")
        for k in ("control", "canary"):
            v = s[k]
            if v.get("calls"):
                print(f"  {k:<8} {v['calls']:>6} calls  failures {v['failure']:.1%}  refusals {v['refusals']:.1%}  "
                      f"contract {v['contract_failures']:.1%}  errors {v['errors']:.1%}  fallbacks {v['fallbacks']:.1%}  "
                      f"tokens out {v['tokens_out'] or 0:.0f}  p50 {v['latency_p50'] or 0:.2f}s")
        if s.get("shadow"):
            print("  shadow   " + ", ".join(f"{k} {v}" for k, v in s["shadow"].items()))
        if "token_ratio" in s:
            print(f"  canary uses {s['token_ratio']}x the output tokens of control")
        print(f"\nDecision: {s['decision'].upper()}: {s['reason']}")
        for w_ in s.get("warnings", []):
            print(f"  watch: {w_}")
        return 1 if s["decision"] == "rollback" else 0
    if a.action == "advance" and not a.force:
        s = ops.rollout_status(cfg, a.route)
        if s["decision"] != "advance":
            sys.exit(f"Not advancing: {s['decision']} ({s['reason']}). Use --force to override.")
    fn = {"shadow": lambda c, r: ops.set_mode(c, r, "shadow"), "start": ops.start_canary, "advance": ops.advance,
          "rollback": ops.rollback, "finish": ops.finish}[a.action]
    cfg = fn(cfg, a.route)
    ops.save_cfg(cfg, a.config)
    r = cfg["routes"][a.route]
    print(f"route {a.route}: mode {r['mode']}, canary {float(r.get('canary_pct', 0)):g}%, primary {r['primary']}"
          + (f", old model kept as fallback until {r['keep_old_until']}" if a.action == "finish" else "")
          + ". Running apps pick this up on their next call (no deploy).")


def cmd_monitor(a):
    from . import ops
    m = ops.monitor(a.log, a.days, a.route)
    if not m["models"]:
        print("No live calls logged yet (the runtime Client writes .precut/live.jsonl).")
        return
    print(f"Last {a.days} days:")
    for model, v in m["models"].items():
        tr = m["token_trend"].get(model)
        print(f"  {model}: {v['calls']} calls, refusals {v['refusals']:.1%}, contract failures {v['contract_failures']:.1%}, "
              f"errors {v['errors']:.1%}, fallbacks {v['fallbacks']:.1%}, {v['tokens_out'] or 0:.0f} tokens out per call"
              + (f" ({tr:+.0%} since the first week)" if tr is not None else ""))
    worst = sorted(((k, v) for k, v in m["tasks"].items() if v.get("calls", 0) >= 5), key=lambda kv: -kv[1]["refusals"])[:5]
    if worst and worst[0][1]["refusals"]:
        print("\nRefusals by request type:")
        for k, v in worst:
            print(f"  {k}: {v['refusals']:.1%} of {v['calls']}")


def cmd_swap(a):
    from .swap import apply, diff, plan
    new_name, _, new_host = a.new.partition("@")
    ch = plan(a.path, a.old, new_name)
    if not ch:
        sys.exit(f"'{a.old}' not found as a quoted string under {a.path}.")
    if a.write:
        for f in apply(ch):
            print(f"updated {f}")
    else:
        print(diff(ch) + f"\n{len(ch)} file(s). Re-run with --write to apply.")
    old_m, new_m = catalog.find(a.old), catalog.find(new_name, new_host or None)
    if old_m and new_m and old_m.host != new_m.host:
        from .hosts import HOSTS
        h = HOSTS.get(new_m.host)
        if h:
            print(f"Note: {new_name} runs on {h.label}. Point the client there too: "
                  f"base_url={h.base_url or '(SDK default)'}, key from ${h.env}.")
    print("Prefer a routing table? `precut init` and `precut rollout` switch without editing code.")


def cmd_site(a):
    from .site import build
    f = build(a.outdir)
    print(f"Wrote {f} ({f.stat().st_size // 1024:,} KB): open it directly or upload it anywhere.")


if __name__ == "__main__":
    sys.exit(main())
