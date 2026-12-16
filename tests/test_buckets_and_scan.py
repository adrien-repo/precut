"""0.1.2: any-key scanning, unknown models, retired search, buckets, tool calls."""
import subprocess
import sys
from pathlib import Path

from precut import catalog
from precut.cases import Case
from precut.compare import compare, tool_text
from precut.harness import assign_buckets, bucket_stats, stratified
from precut.run import Outcome, Result, Target, verdict
from precut.scan import scan_all, status, unknown_rows

ROOT = Path(__file__).parent.parent


def test_any_key_and_not_in_catalog(tmp_path):
    (tmp_path / "config.yaml").write_text(
        "llm: gpt-4.1-mini\n"
        "bedrock:\n  primary: anthropic.claude-3-7-sonnet-20250219-v1:0\n"
        "legacy: claude-2.1\nold: text-davinci-003\nversion: 1.2.3\n", encoding="utf-8")
    hits, unknown = scan_all(str(tmp_path))
    found = {r["model"] for r in status(hits)}
    assert "gpt-4.1-mini" in found                                   # key without "model" in its name
    assert any("claude-3-7-sonnet" in m for m in found)
    names = {u["model"] for u in unknown_rows(unknown)}
    assert {"claude-2.1", "text-davinci-003"} <= names               # long retired, not in the catalog
    assert "1.2.3" not in names                                      # not model-shaped


def test_status_lists_unknown_models(tmp_path):
    (tmp_path / "app.env").write_text("FALLBACK=claude-2.1\n", encoding="utf-8")
    out = subprocess.run([sys.executable, "-m", "precut", "status", str(tmp_path)],
                         capture_output=True, text=True, encoding="utf-8", cwd=ROOT).stdout
    assert "Not in catalog, may already be retired" in out and "claude-2.1" in out


def test_calendar_search_shows_retired_and_unknown():
    run = lambda *a: subprocess.run([sys.executable, "-m", "precut", "calendar", *a],
                                    capture_output=True, text=True, encoding="utf-8", cwd=ROOT).stdout
    assert "RETIRED" in run("--search", "claude-3-7-sonnet", "--days", "30")
    assert "not in the catalog" in run("--search", "claude-2.1")


def _case(i, text, out="ok", tools=False, structured=False):
    req = {"messages": [{"role": "user", "content": text}]}
    if tools:
        req["tools"] = [{"type": "function", "function": {"name": "lookup"}}]
    if structured:
        req["response_format"] = {"type": "json_object"}
    return Case(f"c{i}", req, out)


def test_stratified_keeps_the_rare_tail():
    common = [_case(i, "short question " + "x" * (i % 50)) for i in range(400)]
    rare = [_case(1000 + i, "long contract " + "y" * 30000, tools=True) for i in range(6)]
    picked = stratified(common + rare, per_bucket=20)
    ids = {c.id for c in picked}
    assert all(c.id in ids for c in rare)                            # every rare case kept
    assert len(picked) <= 20 * 4 + 6                                 # common path capped per bucket
    assert any("+ tools" in c.meta["bucket"] for c in picked)


def _result(outcomes, label="cand"):
    m = catalog.find("gpt-4.1-mini")
    return Result(Target(m, label, "candidate"), outcomes)


def _o(c, ok, v=None):
    return Outcome(c, v or ("same" if ok else "changed"), "", 1.0 if ok else 0.2, 1.0, "x", passed=ok)


def test_weak_bucket_cannot_hide_in_the_average():
    short = [_case(i, "s" * 10) for i in range(80)]
    long_ = [_case(100 + i, "l" * 30000, tools=True) for i in range(10)]
    cases = short + long_
    assign_buckets(cases)
    outs = [_o(c, True) for c in short] + [_o(c, i < 6) for i, c in enumerate(long_)]   # 96% overall, 60% in the tail
    noise = _result([_o(c, True) for c in cases[:30]], "noise")
    v, why = verdict(_result(outs), noise)
    assert v != "safe" and "weak bucket" in why
    stats = {b["bucket"]: b for b in bucket_stats(outs)}
    tail = next(b for k, b in stats.items() if "tools" in k)
    assert tail["cases"] == 10 and abs(tail["pass_rate"] - 0.6) < 1e-9 and len(tail["worst"]) == 3


def test_thin_bucket_cannot_pass_silently():
    cases = [_case(i, "s" * 10) for i in range(60)] + [_case(200 + i, "z" * 40000, structured=True) for i in range(3)]
    assign_buckets(cases)
    outs = [_o(c, True) for c in cases]                              # everything passes...
    v, why = verdict(_result(outs), _result([_o(c, True) for c in cases[:30]], "noise"))
    assert v == "review" and "too few to judge" in why               # ...but 3 cases prove nothing


def test_tool_calls_compared_field_by_field():
    a = tool_text([{"name": "refund", "arguments": '{"order_id": "8492014", "amount": 20}'}])
    b = tool_text([{"name": "refund", "arguments": {"amount": 20, "order_id": "8492014"}}])
    c = tool_text([{"name": "refund", "arguments": {"amount": 20, "order_id": "8492015"}}])
    assert compare(a, b)["verdict"] == "same"                        # key order and string-vs-dict ignored
    assert compare(a, c)["verdict"] != "same"


def test_demo_runs_offline_and_catches_the_tail(tmp_path):
    from precut import demo
    from precut.run import verdict as v_
    res = demo.run(str(tmp_path / "demo"), quiet=True)
    by = {r.target.label: v_(r, res["noise"]) for r in res["candidates"]}
    succ = next(v for k, v in by.items() if "successor" in k)
    strict = next(v for k, v in by.items() if "strict" in k)
    alt = next(v for k, v in by.items() if "Nebius" in k)
    assert succ[0] == "risky"                                        # format breaks on the common path
    assert strict[0] == "risky" and "tools" in strict[1]             # prompt fixes the common path, not the tool tail
    assert alt[0] == "review" and "structured" in alt[1]             # changed values hide in the long structured bucket
    assert list((tmp_path / "demo" / ".precut" / "reports").glob("*.html"))


def test_no_default_encoding_anywhere(tmp_path):
    """Windows defaults to cp1252: every file PreCut reads or writes must say utf-8 (0.1.2 crashed on '→')."""
    env = {**__import__("os").environ, "PYTHONWARNDEFAULTENCODING": "1"}
    for args in (["demo", "--dir", str(tmp_path / "d")], ["status", str(tmp_path)]):
        r = subprocess.run([sys.executable, "-W", "error::EncodingWarning", "-m", "precut", *args],
                           capture_output=True, text=True, encoding="utf-8", cwd=ROOT, env=env)
        assert r.returncode == 0 and "EncodingWarning" not in r.stderr, r.stderr[-800:]
    html = next((tmp_path / "d" / ".precut" / "reports").glob("*.html")).read_text(encoding="utf-8")
    assert "→" in html or "×" in html                                # non-ASCII really written


def test_many_tiny_buckets_are_reported_as_unjudged_traffic():
    """Lots of small buckets can hide a large share of traffic that was never judged."""
    from precut.harness import coverage
    cases = [_case(i, "s" * 10) for i in range(60)]
    for k in range(8):                                           # 8 rare shapes, 4 cases each = 32 of 92
        for j in range(4):
            cases.append(_case(1000 + 10 * k + j, "q" * (200 * k + 3000), tools=k % 2 == 0, structured=k % 3 == 0))
    picked = stratified(cases, per_bucket=40)
    outs = [_o(c, True) for c in picked]
    stats = bucket_stats(outs)
    cov = coverage(stats)
    assert cov["unjudged_buckets"] >= 2 and cov["unjudged_share"] > 0.05
    v, why = verdict(_result(outs), _result([_o(c, True) for c in picked[:30]], "noise"))
    assert v == "review" and "of recorded traffic is in" in why


def test_pass_rate_is_weighted_by_real_traffic():
    """Sampling keeps a rare failing bucket whole; the weighted rate reflects what users would see."""
    from precut.harness import coverage
    common = [_case(i, "short " + "x" * (i % 40)) for i in range(1000)]
    rare = [_case(5000 + i, "long " + "y" * 30000, tools=True) for i in range(10)]
    picked = stratified(common + rare, per_bucket=20)
    outs = [_o(c, "tools" not in c.meta["bucket"]) for c in picked]          # the rare bucket fails entirely
    raw = sum(o.passed for o in outs) / len(outs)
    cov = coverage(bucket_stats(outs))
    assert raw < 0.92 and cov["weighted_pass"] > 0.98                    # 1% of traffic, not 11% of the sample


def test_field_differences_name_the_fields():
    note = compare('{"order_id": "1"}', '{"orderId": "1"}')["note"]
    assert note == "fields differ: missing order_id; new orderId"


def test_site_builds(tmp_path):
    out = subprocess.run([sys.executable, "-m", "precut", "site", str(tmp_path)],
                         capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    assert out.returncode == 0, out.stderr[-600:]
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "<!--STEPS-->" not in page and "<!--HELP-->" not in page and "precut status" in page and 'id="data-catalog"' in page
    import html as _h
    from precut.cli import commands_text
    assert _h.escape(commands_text()) in page                              # Get started shows `precut help` verbatim


def test_length_cutoffs_are_saved_and_reusable(tmp_path):
    """Quartile cutoffs move with traffic; reports keep them, and a later run can reuse them."""
    import json as _json
    from precut import demo
    from precut.harness import read_edges
    demo.run(str(tmp_path / "a"), quiet=True)
    rep = next((tmp_path / "a" / ".precut" / "reports").glob("*.json"))
    data = _json.loads(rep.read_text(encoding="utf-8"))
    edges = data["length_edges"]
    assert len(edges) == 3 and "computed from" in data["length_edges_source"]
    for ext in ("md", "html"):
        txt = rep.with_suffix("." + ext).read_text(encoding="utf-8")
        assert f"{edges[0]:,} / {edges[1]:,} / {edges[2]:,} chars" in txt
    assert read_edges(str(rep)) == edges                                   # from a saved report
    assert read_edges("100,1_000,5000") == [100, 1000, 5000]              # or typed
    from precut.harness import read_edges_with_source
    _, src = read_edges_with_source(str(rep))                              # provenance travels with the numbers
    assert rep.name in src and "computed from" in src and data["ran_at"] in src
    assert "typed by hand" in read_edges_with_source("100,1000,5000")[1]
    assert "EDITED" not in src and data["length_edges_fingerprint"]
    # hand-edit one cutoff in a copy: the origin must not be claimed any more
    edited = dict(data, length_edges=[edges[0], edges[1] + 1, edges[2]])
    bad = tmp_path / "edited.json"
    bad.write_text(_json.dumps(edited), encoding="utf-8")
    e2, src2 = read_edges_with_source(str(bad))
    assert e2[1] == edges[1] + 1 and "EDITED" in src2 and "computed from" not in src2
    old = {k: v for k, v in data.items() if k != "length_edges_fingerprint"}   # a report saved before 0.1.9
    legacy = tmp_path / "legacy.json"
    legacy.write_text(_json.dumps(old), encoding="utf-8")
    assert "not verified" in read_edges_with_source(str(legacy))[1]
    # fixed cutoffs: new traffic with a different length mix keeps the same bucket definitions
    shifted = [_case(i, "z" * (50 + 40 * i)) for i in range(40)]
    picked = stratified(shifted, edges=edges, source=src)
    assert all(c.meta["length_edges"] == edges and c.meta["edges_source"] == src for c in picked)


def test_help_lists_every_command_and_fits_a_terminal():
    from precut.cli import COMMANDS
    listed = {name for _, cmds in COMMANDS for name, _, _ in cmds}
    run = lambda *a: subprocess.run([sys.executable, "-m", "precut", *a], capture_output=True, text=True,
                                    encoding="utf-8", cwd=ROOT)
    out = run("help")
    assert out.returncode == 0 and all(f"precut {n}" in out.stdout for n in listed)
    assert max(len(l) for l in out.stdout.splitlines()) <= 80
    assert run().stdout == out.stdout                                     # bare `precut` shows the same list
    import argparse, precut.cli as cli
    seen = {}
    orig = argparse._SubParsersAction.add_parser
    def spy(self, name, **kw):
        seen[name] = True
        return orig(self, name, **kw)
    argparse._SubParsersAction.add_parser = spy
    try:
        cli.main(["help"])
    finally:
        argparse._SubParsersAction.add_parser = orig
    assert set(seen) == listed, set(seen) ^ listed                        # no command missing from the list
    assert run("help", "calendar").stdout.startswith("usage: precut calendar")
