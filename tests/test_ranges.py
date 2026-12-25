"""0.1.11: a bucket passes only when the low end of its 95% range clears the bar."""
from precut import catalog
from precut.cases import Case
from precut.harness import assign_buckets, auto_per_bucket, bucket_stats, cases_needed, pct, wilson
from precut.run import Outcome, Result, Target, verdict


def _case(i, text):
    return Case(f"c{i}", {"messages": [{"role": "user", "content": text}]}, "ok", "gpt-4.1-mini")


def _o(c, ok):
    return Outcome(c, "same" if ok else "changed", "", 1.0 if ok else 0.2, 1.0, "x", passed=ok)


def _result(outcomes, label="cand"):
    return Result(Target(catalog.find("gpt-4.1-mini"), label, "candidate"), outcomes)


def test_wilson_matches_the_reddit_numbers():
    lo, hi = wilson(40, 40)
    assert abs(lo - 0.912) < 0.001 and hi == 1.0          # 40/40 could really be ~91%
    assert wilson(39, 40)[0] < 0.90                          # 39/40 does not clear a 90% bar
    assert abs(wilson(5, 5)[0] - 0.566) < 0.001              # 5/5 says little
    assert cases_needed(0.95) == 73                          # ~73/73 to clear 95%
    assert cases_needed(0.90) == 35
    assert cases_needed(0.90, 0.85) is None                  # below the bar: never clears


def test_sample_size_follows_the_gate():
    assert auto_per_bucket(0.90) == 53                       # room for one miss
    assert auto_per_bucket(0.95) == 110
    assert auto_per_bucket(0.50) == 40                       # never below the old default


def test_pct_shows_which_side_of_the_bar():
    assert pct(0.898, 0.90) == "89.8%"
    assert pct(0.901, 0.90) == "90.1%"
    assert pct(0.70, 0.90) == "70%"


def test_bucket_status():
    cases = [_case(i, "s" * 10) for i in range(40)]
    assign_buckets(cases)
    b, = bucket_stats([_o(c, True) for c in cases], bar=0.90)
    assert b["status"] == "clears" and b["passed"] == 40
    b, = bucket_stats([_o(c, i > 0) for i, c in enumerate(cases)], bar=0.90)
    assert b["status"] == "unproven" and b["cases_needed"] > 40     # 39/40: 97.5% but could be 87%
    b, = bucket_stats([_o(c, True) for c in cases], bar=0.95)
    assert b["status"] == "unproven"                                 # perfect 40/40 cannot clear 95%
    b, = bucket_stats([_o(c, i >= 8) for i, c in enumerate(cases)], bar=0.90)
    assert b["status"] == "below"
    b, = bucket_stats([_o(c, True) for c in cases[:3]], bar=0.90)
    assert b["status"] == "thin"


def test_perfect_but_small_bucket_is_not_safe():
    big = [_case(i, "s" * 10) for i in range(60)]
    small = [_case(100 + i, "l" * 30000) for i in range(12)]          # 12/12 passes, range 76%-100%
    cases = big + small
    assign_buckets(cases)
    outs = [_o(c, True) for c in cases]
    v, why = verdict(_result(outs), _result([_o(c, True) for c in cases[:30]], "noise"))
    assert v == "review" and "too small to show" in why


# 0.1.12: size buckets so a model that is really good passes most of the time

def test_clear_chance_matches_the_reddit_numbers():
    from precut.harness import all_clear_chance, clear_chance
    assert abs(clear_chance(53, 0.98, 0.90) - 0.71) < 0.01         # one bucket of 53 at a real 98%
    assert abs(all_clear_chance([53] * 4, 0.98, 0.90) - 0.26) < 0.01   # all four: about 1 in 4
    assert clear_chance(100, 0.88, 0.90) < 0.01                     # a really bad model still almost never clears
    assert clear_chance(10, 0.99, 0.90) == 0.0                      # too small to ever clear 90%


def test_size_for_a_good_model():
    from precut.harness import all_clear_chance, size_for
    n = size_for(0.90, 0.98, 4)
    assert 95 <= n <= 105                                           # ~100 per bucket for 4 buckets
    assert all_clear_chance([n] * 4, 0.98, 0.90) >= 0.80
    assert size_for(0.90, 0.98, 8) > n                              # more buckets need more per bucket
    assert size_for(0.90, 0.90, 4) is None                          # expecting only the bar: impossible


def test_expect_rate_must_be_above_the_gate(tmp_path):
    import json, subprocess, sys
    rec = tmp_path / "rec.jsonl"
    rec.write_text("".join(json.dumps({"host": "openai", "model": "gpt-4.1-mini", "output": "ok", "usage": {},
                                       "request": {"messages": [{"role": "user", "content": f"q{i}"}]}}) + "\n"
                           for i in range(20)), encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "precut", "run", "-m", "gpt-4.1-mini", "--cases", str(rec),
                        "--expect-rate", "0.89"], capture_output=True, text=True, encoding="utf-8", cwd=tmp_path,
                       env={**__import__("os").environ, "PYTHONPATH": str(__import__("pathlib").Path(__file__).parent.parent)})
    assert r.returncode != 0 and "must be above --gate" in r.stderr
