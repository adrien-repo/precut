import json, os, subprocess, sys
from pathlib import Path
import pytest

from precut.compare import compare
from precut.scan import scan, status
from precut import swap, catalog
from precut.export import promptfoo_config
from precut.run import resolve
from precut.cases import load

ROOT = Path(__file__).parent.parent


@pytest.mark.parametrize("today,new,verdict", [
    ('{"order_id": "8492014", "category": "shipping"}', '```json\n{"category":"shipping","order_id":"8492014"}\n```', "same"),
    ('{"order_id": "8492014"}', 'Here is the extracted order: {"order_id": "8492014"}', "format"),
    ('{"order_id": "8492014", "category": "shipping"}', '{"order_number": "8492014", "category": "shipping"}', "format"),
    ("8,492,014", "8492014", "same"),
    ("8492014", "The 7-digit order number is 8492014.", "format"),
    ("4057127", "9910422", "changed"),
    ("8492014", "8492015", "changed"),                       # IDs: no tolerance on whole numbers
    ("12.345", "12.35", "same"),                             # decimals: rounding tolerated
    ("billing", "Billing.", "same"),
    ("billing", "This ticket is about billing.", "format"),
    ("billing", "login", "changed"),
    ("The app crashes when uploading a profile photo.", "The app crashes when uploading a profile photo!", "same"),
    ("A short summary of the support ticket.", "I cannot help with that request.", "refusal"),
    ("anything", None, "error"),
])
def test_compare(today, new, verdict):
    assert compare(today, new)["verdict"] == verdict


def test_scan_status_swap(tmp_path):
    app = tmp_path / "support_bot.py"
    app.write_text('client.chat.completions.create(model="gpt-4.1-mini", messages=m)\nOTHER = "not-a-model"\n', encoding="utf-8")
    (tmp_path / "cfg.yaml").write_text("model: gpt-4.1-mini\n", encoding="utf-8")
    hits = scan(str(tmp_path))
    assert {h.written for h in hits} == {"gpt-4.1-mini"} and len(hits) == 2
    row = status(hits)[0]
    assert row["retires"] and row["successor"] == "gpt-6-luna" and row["uses"] == 2
    ch = swap.plan(str(tmp_path), "gpt-4.1-mini", "gpt-6-luna")
    assert "support_bot.py" in "".join(ch) and '+client.chat.completions.create(model="gpt-6-luna"' in swap.diff(ch)
    swap.apply(ch)
    assert '"gpt-6-luna"' in app.read_text(encoding="utf-8")


def test_promptfoo_export(tmp_path):
    from fakes import make_cases
    f = tmp_path / "r.jsonl"; f.write_text("\n".join(json.dumps(r) for r in make_cases(6)), encoding="utf-8")
    cases = load(str(f))
    cfg = promptfoo_config(cases, [resolve("Qwen/Qwen3-235B-A22B-Instruct-2507@nebius")], "t")
    assert "openai:chat:Qwen/Qwen3-235B-A22B-Instruct-2507" in cfg and "apiKeyEnvar: NEBIUS_API_KEY" in cfg
    assert cfg.count("- description:") == 6 and "type: is-json" in cfg and "type: equals" in cfg


def test_recorder_with_openai_sdk(tmp_path):
    """Real OpenAI SDK + `import precut.record` -> one line in recordings.jsonl."""
    pytest.importorskip("openai")
    from fakes import Fake, make_cases
    fake = Fake(make_cases(3))
    script = tmp_path / "job.py"
    prompt = make_cases(3)[0]["request"]["messages"][0]["content"]
    script.write_text(f"""
import precut.record
import openai
c = openai.OpenAI(base_url={fake.url!r}, api_key="k")
r = c.chat.completions.create(model="gpt-4.1-mini", messages=[{{"role": "user", "content": {prompt!r}}}], max_tokens=20)
print(r.choices[0].message.content)
""", encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT), NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    out = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
    fake.close()
    assert out.returncode == 0, out.stderr
    rec = [json.loads(l) for l in (tmp_path / ".precut" / "recordings.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rec) == 1 and rec[0]["model"] == "gpt-4.1-mini" and rec[0]["output"] == out.stdout.strip()
    assert rec[0]["request"]["max_tokens"] == 20
    assert (tmp_path / ".precut" / ".gitignore").read_text(encoding="utf-8") == "*\n"


def test_cli_status_and_calendar(tmp_path):
    (tmp_path / "support_bot.py").write_text('MODEL = "gpt-4.1-mini"\n', encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    r = subprocess.run([sys.executable, "-m", "precut", "status", str(tmp_path)], capture_output=True, text=True, encoding="utf-8", env=env)
    assert r.returncode == 0 and "gpt-6-luna" in r.stdout and "precut run -m gpt-4.1-mini -c successor" in r.stdout
    r = subprocess.run([sys.executable, "-m", "precut", "calendar", "--days", "30", "--hosts", "openai"], capture_output=True, text=True, encoding="utf-8", env=env)
    assert r.returncode == 0 and "gpt-4.1-mini" in r.stdout
