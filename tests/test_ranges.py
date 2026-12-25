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
