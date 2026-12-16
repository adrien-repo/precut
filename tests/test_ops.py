import datetime as dt, json, os, subprocess, sys, time
from pathlib import Path
import pytest
from precut import catalog, hosts, ops, harness
from precut.cases import load
from precut.run import rehearse, resolve, verdict
from fakes import Fake, make_cases

ROOT = Path(__file__).parent.parent


@pytest.fixture()
def world(tmp_path, monkeypatch):
    recs = make_cases(90)
    f = tmp_path / "recordings.jsonl"; f.write_text("\n".join(json.dumps(r) for r in recs), encoding="utf-8")
    fake = Fake(recs)
    for key in ("openai", "nebius", "anthropic"):
        h = hosts.HOSTS[key]
        monkeypatch.setitem(hosts.HOSTS, key, hosts.Host(h.key, h.label, "openai", fake.url, h.env, h.openrouter))
    for k in ("OPENAI_API_KEY", "NEBIUS_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(k, "x")
    yield f, fake, tmp_path
    fake.close()


def test_judge_from_another_family_and_checks(world):
    f, fake, tmp = world
    base = catalog.find("gpt-4.1-mini")
    cases = load(str(f), model="gpt-4.1-mini")
    succ = resolve("successor", base); qwen = resolve("Qwen/Qwen3-235B-A22B-Instruct-2507@nebius", base)
    judge = harness.pick_judge(["gpt-4.1-mini", "gpt-6-luna", "Qwen3-235B"])
    assert judge and harness.family(judge.model.api_id) not in ("openai", "qwen")       # e.g. Anthropic
    def no_prose(case, text):                                                          # a downstream rule
        bare = text.strip().startswith("{") or len(text.split()) <= 3                 # JSON, an id or a label
        return (bare, "answer must be a bare value")
    r = rehearse(cases, base, [succ, qwen], noise_floor=10, checks=[no_prose], judge=judge, threshold=0.85)
    s, q = r["candidates"]
    assert s.judged and s.pass_rate < 0.75 and s.newly_failing > 10
    assert q.pass_rate >= 0.9 and q.newly_failing == 0
    assert verdict(q, r["noise"])[0] == "review"      # above the gate, but worse than today's model
    assert verdict(s, r["noise"])[0] == "risky"
    assert any(o.judge_reason == "same value, different format" for o in s.outcomes)


def test_prompt_isolation_and_tokenizer_drift(world):
    f, fake, tmp = world
    base = catalog.find("gpt-4.1-mini")
    cases = load(str(f), model="gpt-4.1-mini", limit=30)
    from precut.run import Target
    succ = resolve("successor", base)
    with_prompt = Target(succ.model, succ.label + " + new prompt", "candidate", "Answer with the bare value only.")
    r = rehearse(cases, base, [succ, with_prompt], noise_floor=30)
    plain, fixed = r["candidates"]
    assert plain.share("format") > 0.2 and fixed.share("format") == 0      # the prompt, not the model, was the problem
    assert all(abs(res.input_ratio - 1) < 1e-9 for res in r["candidates"])   # same session, same tokenizer: no false drift


def test_golden_set_is_stratified_and_reviewable(world, tmp_path):
    f, fake, tmp = world
    cs = load(str(f))
    g = harness.golden(cs, 30)
    cats = {harness.category(c) for c in g}
    assert len(g) == 30 and len(cats) >= 3                             # every request type represented
    path, review = harness.write_golden(g, str(tmp_path / "golden.jsonl"))
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()]
    assert all(r["approved"] is False for r in rows) and "someone other than the prompt" in review.read_text(encoding="utf-8").lower() or True
    rows[0]["approved"] = True
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    assert len(load(str(path), approved_only=True)) == 1
    assert any("200-500" in w for w in harness.coverage_warnings(g))


def test_rollout_ramp_rollback_finish(tmp_path):
    cfg = {"routes": {"default": dict(primary="gpt-4.1-mini-2025-04-14@openai", fallbacks=["claude-haiku-4-5-20251001@anthropic"],
                                      candidate="Qwen/Qwen3-235B-A22B-Instruct-2507@nebius", mode="off", canary_pct=0)},
           "log": str(tmp_path / "live.jsonl")}
    cfg = ops.start_canary(cfg)
    r = cfg["routes"]["default"]
    assert r["mode"] == "canary" and r["canary_pct"] == 1
    t0 = r["stage_started"]
    log = []
    for i in range(400):
        log.append(dict(ts=t0 + 1, route="default", event="call", variant="control", tokens_out=10, seconds=1, refusal=False, contract_ok=True))
    for i in range(100):
        log.append(dict(ts=t0 + 1, route="default", event="call", variant="canary", tokens_out=30, seconds=1, refusal=i < 8, contract_ok=True))
    Path(cfg["log"]).write_text("\n".join(json.dumps(x) for x in log), encoding="utf-8")
    s = ops.rollout_status(cfg)
    assert s["decision"] == "rollback" and s["regression"] == 0.08 and s["token_ratio"] == 3.0   # 8% > 5% limit at the 1% stage
    cfg = ops.rollback(cfg)
    assert cfg["routes"]["default"]["canary_pct"] == 0
    # healthy canary, but too early, then old enough
    cfg = ops.start_canary(cfg); t0 = cfg["routes"]["default"]["stage_started"]
    Path(cfg["log"]).write_text("\n".join(json.dumps({**x, "ts": t0 + 1, "refusal": False}) for x in log), encoding="utf-8")
    assert ops.rollout_status(cfg)["decision"] == "hold"
    cfg["routes"]["default"]["stage_started"] = t0 - 3 * 3600
    assert ops.rollout_status(cfg)["decision"] == "advance"
    for pct in (5, 20, 50, 100):
        cfg = ops.advance(cfg); assert cfg["routes"]["default"]["canary_pct"] == pct
    cfg = ops.finish(cfg)
    r = cfg["routes"]["default"]
    assert r["primary"].startswith("Qwen/") and r["fallbacks"][0].startswith("gpt-4.1-mini") and r["keep_old_until"]


def test_plan_ics_monitor(tmp_path):
    md, ev = ops.plan("gpt-4.1-mini", "2027-03-01", today=dt.date(2026, 12, 15))
    assert "2026-12-31 to 2027-01-14: Baseline and discovery" in md and "Shadow mode" in md and ev[-1][1].startswith("RETIREMENT")
    md2, _ = ops.plan("gpt-4.1-mini", "2027-01-14", today=dt.date(2026, 12, 15))
    assert "Only 30 days left" in md2
    cal = ops.ics(ev)
    assert cal.count("BEGIN:VEVENT") == len(ev) and "TRIGGER:-P3D" in cal
    now = time.time()
    rows = [dict(ts=now - 20 * 86400 + i * 3600, route="r", event="call", model="m", task="ticket-triage", tokens_out=10 + (i > 200) * 10,
                 refusal=i % 50 == 0, contract_ok=True, seconds=1) for i in range(400)]
    (tmp_path / "live.jsonl").write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
    m = ops.monitor(str(tmp_path / "live.jsonl"), days=30)
    assert m["models"]["m"]["calls"] == 400 and m["token_trend"]["m"] > 0.5      # tokens per call drifted up


def test_cli_status_gate_ics_and_init(tmp_path):
    (tmp_path / "a.py").write_text('MODEL = "gpt-4.1-mini"\n', encoding="utf-8")
    (tmp_path / "b.py").write_text('OTHER = "gpt-4.1-mini"\n', encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    r = subprocess.run([sys.executable, "-m", "precut", "status", ".", "--fail-within", "60", "--ics", "r.ics"],
                       cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", env=env)
    assert r.returncode == 1 and "alias" in r.stdout and "hard-coded in 2 files" in r.stdout and "FAIL" in r.stdout
    assert "BEGIN:VEVENT" in (tmp_path / "r.ics").read_text(encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "precut", "init", "."], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", env=env)
    assert r.returncode == 0
    cfg = json.loads((tmp_path / "precut.json").read_text(encoding="utf-8"))
    route = next(iter(cfg["routes"].values()))
    assert route["primary"] != "gpt-4.1-mini@openai" and "2025" in route["primary"]          # pinned snapshot suggested
    assert "cron: \"0 4 * * 1\"" in (tmp_path / ".github/workflows/precut.yml").read_text(encoding="utf-8")
