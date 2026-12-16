import json, time
import pytest
from precut import hosts
from precut.runtime import Client, ModelError, bucket, check_route, is_pinned
from fakes import Fake, make_cases

CASES = make_cases(40)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    fake = Fake(CASES, gone={"gpt-4.1-mini-2025-04-14"} if False else set())
    for key in ("openai", "nebius", "anthropic"):
        h = hosts.HOSTS[key]
        monkeypatch.setitem(hosts.HOSTS, key, hosts.Host(h.key, h.label, "openai", fake.url, h.env, h.openrouter))
    for k in ("OPENAI_API_KEY", "NEBIUS_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("PRECUT_QUIET", "1")
    cfg = tmp_path / "precut.json"
    def write(**route):
        base = dict(primary="gpt-4.1-mini-2025-04-14@openai", fallbacks=["Qwen/Qwen3-235B-A22B-Instruct-2507@nebius"],
                    candidate="gpt-6-luna@openai", mode="off", canary_pct=0, experiment_id="mig-1",
                    expect={"type": "number"})
        base.update(route)
        cfg.write_text(json.dumps({"routes": {"default": base}, "log": str(tmp_path / "live.jsonl")}), encoding="utf-8")
        time.sleep(0.01)
    yield fake, cfg, write, tmp_path
    fake.close()


def msgs(i=0):
    return CASES[i * 3]["request"]["messages"]          # order-number extraction cases


def logs(tmp):
    return [json.loads(l) for l in (tmp / "live.jsonl").read_text(encoding="utf-8").splitlines()]


def test_canary_split_is_stable_and_rollback_is_a_config_edit(env):
    fake, cfg, write, tmp = env
    write(mode="canary", canary_pct=20)
    c = Client(str(cfg))
    variants = {u: c.chat(msgs(), user_id=f"u{u}").variant for u in range(300)}
    share = sum(v == "canary" for v in variants.values()) / 300
    assert 0.12 < share < 0.28
    assert all(c.chat(msgs(), user_id=f"u{u}").variant == variants[u] for u in range(30))   # sticky per user
    write(mode="canary", canary_pct=0)                                                      # rollback
    assert all(c.chat(msgs(), user_id=f"u{u}").variant == "control" for u in range(50))


def test_fallback_on_retired_model_but_not_on_other_errors(env):
    fake, cfg, write, tmp = env
    write()
    c = Client(str(cfg))
    fake.gone.add("gpt-4.1-mini-2025-04-14")
    r = c.chat(msgs())
    assert r.fallback_used and r.model.startswith("Qwen/") and r.text == CASES[0]["output"]
    ev = [x["event"] for x in logs(tmp)]
    assert ev[-2:] == ["fallback", "call"]
    fake.gone.clear(); fake.broken.add("gpt-4.1-mini-2025-04-14")
    with pytest.raises(ModelError):
        c.chat(msgs())


def test_shadow_mode_logs_and_compares_without_serving(env):
    fake, cfg, write, tmp = env
    write(mode="shadow")
    c = Client(str(cfg))
    served = [c.chat(msgs(i)).text for i in range(12)]
    c.close()
    assert served == [CASES[i * 3]["output"] for i in range(12)]          # users only ever see production
    sh = [x for x in logs(tmp) if x["event"] == "shadow"]
    assert len(sh) == 12 and any(x["verdict"] == "format" for x in sh)
    assert all("text" not in x for x in logs(tmp))                        # no prompt/answer text by default
    assert any(x["contract_ok"] is False for x in sh)                     # wrapped numbers fail the contract


def test_route_checks():
    w = " ".join(check_route("r", dict(primary="gpt-4.1-mini@openai", fallbacks=["gpt-4.1-mini@openai"])))
    assert "alias" in w and "same identifier" in w and "one provider" in w and "retires" in w
    assert is_pinned("claude-sonnet-4-20250514") and not is_pinned("claude-sonnet-4-6")
    assert bucket("e", "u1") == bucket("e", "u1") and 0 <= bucket("e", "u2") < 10_000


def test_per_model_prompt(env):
    fake, cfg, write, tmp = env
    write(mode="canary", canary_pct=100, prompts={"gpt-6-luna@openai": "Answer with the number only. No words."})
    Client(str(cfg)).chat(msgs())
    sent = fake.calls[-1]
    assert sent["model"] == "gpt-6-luna" and sent["messages"][0] == {"role": "system", "content": "Answer with the number only. No words."}
