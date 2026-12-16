"""Single-file demo page: `precut site OUTDIR`."""
from __future__ import annotations

import html as H
import json
import time
from pathlib import Path

def _slug(text: str, seen: dict) -> str:
    """GitHub-style heading anchor."""
    import re
    base = re.sub(r"[^\w\- ]", "", text.lower()).strip().replace(" ", "-")
    n = seen.get(base, 0)
    seen[base] = n + 1
    return base if n == 0 else f"{base}-{n}"


def md_to_html(md: str) -> tuple[str, list]:
    """Render the README. Returns (html, toc) where toc = [(level, id, text)]."""
    import html as H
    import re

    def inline(t):
        t = H.escape(t)
        t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
        t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"(?<![*\w])\*([^*\s][^*]*)\*(?!\*)", r"<em>\1</em>", t)
        t = re.sub(r"\[([^\]]+)\]\(((?:https?://|#)[^)]+)\)", r'<a href="\2">\1</a>', t)
        return t

    ALERTS = {"NOTE": ("note", "Note"), "TIP": ("tip", "Tip"), "IMPORTANT": ("important", "Important"),
              "WARNING": ("warning", "Warning"), "CAUTION": ("caution", "Caution")}
    out, toc, seen, lines, i = [], [], {}, md.splitlines(), 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("```"):
            lang = ln[3:].strip()
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            body = H.escape("\n".join(lines[i + 1:j]))
            if lang == "output":
                out.append('<pre class="out"><span class="outlabel">output</span><code>' + body + "</code></pre>")
            else:
                out.append('<pre><button class="copy">copy</button><code>' + body + "</code></pre>")
            i = j + 1
            continue
        m = re.match(r"(#{1,4}) (.*)", ln)
        if m:
            n, text = len(m.group(1)), m.group(2)
            plain = re.sub(r"[`*]", "", text)
            hid = _slug(plain, seen)
            if n in (2, 3):
                toc.append((n, hid, plain))
            out.append(f'<h{n} id="{hid}"><a class="anchor" href="#{hid}" aria-label="Link to this section">#</a>{inline(text)}</h{n}>')
        elif ln.startswith(">"):
            block = []
            while i < len(lines) and lines[i].startswith(">"):
                block.append(lines[i][1:].lstrip())
                i += 1
            am = re.match(r"\[!(\w+)\]", block[0]) if block else None
            if am and am.group(1) in ALERTS:
                cls, title = ALERTS[am.group(1)]
                out.append(f'<div class="callout {cls}"><p class="callout-title">{title}</p><p>{inline(" ".join(block[1:]))}</p></div>')
            else:
                out.append("<blockquote><p>" + inline(" ".join(block)) + "</p></blockquote>")
            continue
        elif ln.startswith("|") and i + 1 < len(lines) and re.match(r"\|[-| :]+\|", lines[i + 1]):
            head = [c.strip() for c in ln.strip("|").split("|")]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].startswith("|"):
                rows.append([c.strip() for c in lines[j].strip("|").split("|")])
                j += 1
            out.append('<div class="tablewrap"><table><thead><tr>' + "".join(f"<th>{inline(c)}</th>" for c in head)
                       + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows)
                       + "</tbody></table></div>")
            i = j
            continue
        elif re.match(r"\s*[-*] ", ln):
            items = []
            while i < len(lines) and re.match(r"\s*[-*] ", lines[i]):
                item = re.sub(r"\s*[-*] ", "", lines[i], count=1)
                i += 1
                while i < len(lines) and re.match(r"\s{2,}\S", lines[i]) and not re.match(r"\s*[-*] ", lines[i]):
                    item += " " + lines[i].strip()   # wrapped continuation line
                    i += 1
                items.append(inline(item))
            out.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
            continue
        elif ln.strip():
            para = [ln]
            while i + 1 < len(lines) and lines[i + 1].strip() and not re.match(r"(#|```|\||>|\s*[-*] )", lines[i + 1]):
                i += 1
                para.append(lines[i])
            out.append("<p>" + inline(" ".join(para)) + "</p>")
        i += 1
    return "\n".join(out), toc


def docs_page(md: str) -> str:
    """README -> GitHub-docs-style layout: sidebar, summary with links, article."""
    import html as H
    body, toc = md_to_html(md)
    side = []
    for lvl, hid, text in toc:
        side.append(f'<li class="l{lvl}"><a href="#{hid}">{H.escape(text)}</a></li>')
    summary = "".join(f'<li><a href="#{hid}">{H.escape(t)}</a></li>' for lvl, hid, t in toc if lvl == 2)
    # the README's h1 + first paragraph become the article header; the summary goes right after
    head_end = body.index("</p>") + 4 if "</p>" in body else 0
    head, rest = body[:head_end], body[head_end:]
    return (f'<div class="docs-layout"><aside class="sidebar"><p class="sidebar-title">Documentation</p>'
            f'<ul>{"".join(side)}</ul></aside>'
            f'<article class="markdown-body">{head}'
            f'<div class="summary"><p class="summary-title">In this article</p><ul>{summary}</ul></div>'
            f'{rest}</article></div>')



STEPS = [
    ("Know what retires", "Scans your code for model names; flags retirements, aliases and missing fallbacks.",
     "precut status",
     """  model                        retires     in                 official successor
  claude-3-7-sonnet-20250219   2026-11-13  RETIRED 32d ago    claude-sonnet-5-5
  gpt-4.1-mini                 2027-01-14  30d                gpt-6-luna

Checks:
  ! claude-3-7-sonnet-20250219 is listed as retired since 2026-11-13.
  ! gpt-4.1-mini is an alias: pin a dated snapshot, e.g. 'gpt-4.1-mini-2025-04-14'.
  ! No precut.json: no central routing table, fallback or rollback switch yet."""),
    ("Record real traffic", "One line saves real requests and today's answers, locally, as your test set.",
     "import precut.record      # first line of your app",
     """.precut/recordings.jsonl   (120 calls, never uploaded, git-ignored)"""),
    ("Rehearse the swap", "Replays them on the official successor and alternatives, judged against today's answers.",
     "precut run -m gpt-4.1-mini -c successor -c Qwen/Qwen3-235B-A22B-Instruct-2507@nebius --judge auto",
     """  model                                        verdict  same/close  format  out tok  per month
  gpt-4.1-mini (today's model, re-run)         -             100%      0%        2    $366.30
  gpt-6-luna @ OpenAI (official successor)     risky          58%     42%       27     $98.26
  Qwen/Qwen3-235B-A22B-Instruct-2507 @ Nebius  review         93%      0%        2    $182.34

gpt-6-luna: RISKY: 58% of cases pass (gate 90%); answers use 10.8x the output tokens
    [format] same number, wrapped in text | judge 0.60: same value, different format"""),
    ("Switch through a canary", "A routing table your app reads: shadow first, then 1% to 100% of users, with health limits.",
     "precut rollout start --route ticket-triage\nprecut rollout status --route ticket-triage",
     """  control     336 calls  failures 0.0%  refusals 0.0%  contract 0.0%  tokens out 2
  canary       64 calls  failures 0.0%  refusals 0.0%  contract 0.0%  tokens out 6

Decision: HOLD: 24.0 more hour(s) at 20% before advancing
  watch: canary uses 3.0x the output tokens (cost and rate limits)"""),
    ("Undo in seconds", "Rollback is a config edit that running apps pick up on their next call. No deployment.",
     "precut rollout rollback --route ticket-triage",
     """route ticket-triage: mode canary, canary 0%, primary gpt-4.1-mini-2025-04-14@openai.
Running apps pick this up on their next call (no deploy)."""),
]

KEEP = ("mode", "litellm_provider", "input_cost_per_token", "output_cost_per_token", "deprecation_date", "successor_model")


def _steps() -> str:
    out = []
    for i, (title, text, code, output) in enumerate(STEPS, 1):
        code = H.escape(code.replace("\\n", "\n"))           # outside the f-string: Python < 3.12
        out.append(f'''<div class="step"><div class="step-text"><span class="step-n">{i}</span><h3>{H.escape(title)}</h3><p>{H.escape(text)}</p></div>
<pre><button class="copy">copy</button><code>{code}</code></pre>
<pre class="out"><span class="outlabel">output</span><code>{H.escape(output)}</code></pre></div>''')
    return "\n".join(out)


def _help() -> str:
    """`precut help` and its exact console output, from the same list the command line uses."""
    from ..cli import commands_text
    return ('''<div class="step" id="all-commands-start"><div class="step-text"><span class="step-n">?</span><h3>Every command</h3>'''
            '''<p>One list in your terminal; <code>precut help COMMAND</code> shows the options of one command.</p></div>'''
            '''<pre><button class="copy">copy</button><code>precut help</code></pre>'''
            f'''<pre class="out"><span class="outlabel">output</span><code>{H.escape(commands_text())}</code></pre></div>''')


def build(outdir: str) -> Path:
    from ..catalog import _fetch
    here = Path(__file__).parent
    page = (here / "index.html").read_text(encoding="utf-8")
    page = page.replace("<!--STEPS-->", _steps())
    page = page.replace("<!--HELP-->", _help())
    docs, readme = here / "docs.html", here / "README.md"
    if docs.exists():                       # hand-edited Docs tab, as published in docs/index.html
        page = page.replace("<!--DOCS-->", docs.read_text(encoding="utf-8"))
    elif readme.exists():
        page = page.replace("<!--DOCS-->", docs_page(readme.read_text(encoding="utf-8")))
    report = here / "sample_report.md"
    if report.exists():
        page = page.replace("<!--REPORT-->", '<div class="markdown-body">' + md_to_html(report.read_text(encoding="utf-8"))[0] + "</div>")
    path = _fetch(False)
    if not path:
        raise RuntimeError("no catalog to snapshot (run `precut update` first)")
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    models = {k: {f: v[f] for f in KEEP if f in v} for k, v in raw.items()
              if isinstance(v, dict) and v.get("mode") == "chat" and v.get("input_cost_per_token") is not None}
    data = {"snapshot": time.strftime("%Y-%m-%d"), "models": models}
    page = page.replace("<!--DATA-->", '<script type="application/json" id="data-catalog">'
                        + json.dumps(data, separators=(",", ":")).replace("</", "<\\/") + "</script>")
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(page, encoding="utf-8")
    return out / "index.html"
