import json, os
from pathlib import Path
import pytest

from precut import catalog, hosts
from precut.cases import load
from precut.run import rehearse, resolve, verdict
from precut.report import markdown, html_report, rows
from fakes import Fake, make_cases


@pytest.fixture()
def world(tmp_path, monkeypatch):
    recs = make_cases()
    f = tmp_path / "recordings.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in recs), encoding="utf-8")
    fake = Fake(recs)
    for key in ("openai", "nebius"):
        h = hosts.HOSTS[key]
        monkeypatch.setitem(hosts.HOSTS, key, hosts.Host(h.key, h.label, h.sdk, fake.url, h.env, h.openrouter))
    monkeypatch.setenv("OPENAI_API_KEY", "x"); monkeypatch.setenv("NEBIUS_API_KEY", "y")
    yield f
    fake.close()


def test_catalog_knows_the_retirement():
    m = catalog.find("gpt-4.1-mini")
    assert m.retires and catalog.successor_of(m).api_id == "gpt-6-luna"


def test_full_rehearsal(world):
    base = catalog.find("gpt-4.1-mini")
    cases = load(str(world), model="gpt-4.1-mini")
    succ = resolve("successor", base)
    qwen = resolve("Qwen/Qwen3-235B-A22B-Instruct-2507@nebius", base)
    r = rehearse(cases, base, [succ, qwen], noise_floor=20, concurrency=8)
    s, q = r["candidates"]
    assert r["noise"].ok == 1.0                              # today's model agrees with itself here
    assert s.share("format") > 0.2 and verdict(s, r["noise"])[0] == "risky"
    assert q.ok > 0.9 and verdict(q, r["noise"])[0] == "review"
    assert "different content" in verdict(q, r["noise"])[1]
    assert abs(rows(r)[0]["cost_vs_today"]) < 1e-9          # today's model vs itself: 0%
    assert s.tokens_out_median > q.tokens_out_median          # successor is wordier
    assert r["daily_volume"] and 55 <= r["daily_volume"] <= 65    # 120 cases over 2 days
    md, page = markdown(r), html_report(r)
    assert "gpt-6-luna" in md and "wrapped in text" in md and "<table>" in page
    out = Path(os.environ.get("PRECUT_SAMPLE_OUT", "/tmp/precut-sample"))
    out.mkdir(exist_ok=True)
    (out / "rows.json").write_text(json.dumps(rows(r), default=str, indent=1), encoding="utf-8")
    (out / "report.md").write_text(md, encoding="utf-8"); (out / "report.html").write_text(page, encoding="utf-8")
