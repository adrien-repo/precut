"""Hand a rehearsal to promptfoo for deeper quality checks (LLM judges, custom rubrics).

precut does the retirement workflow (which models, which real requests, cost, verdict);
promptfoo is the mature evaluation engine. This writes a promptfooconfig.yaml from your recorded
requests and today's answers. Check it against your promptfoo version before relying on it.
"""
from __future__ import annotations

import json

from .compare import kind
from .hosts import HOSTS


def _q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)        # JSON strings are valid YAML scalars


def provider(t) -> list[str]:
    h = HOSTS.get(t.model.host)
    if h and h.sdk == "anthropic":
        return [f"  - id: anthropic:messages:{t.model.api_id}", f"    label: {_q(t.label)}"]
    lines = [f"  - id: openai:chat:{t.model.api_id}", f"    label: {_q(t.label)}"]
    if h and h.base_url:
        lines += ["    config:", f"      apiBaseUrl: {_q(h.base_url.rstrip('/'))}", f"      apiKeyEnvar: {h.env}"]
    return lines


def promptfoo_config(cases, targets, title="rehearsal") -> str:
    out = [f"description: {_q(title)}", "prompts:", "  - '{{ messages | dump }}'", "providers:"]
    for t in targets:
        out += provider(t)
    out.append("tests:")
    for c in cases:
        out.append(f"  - description: {_q('case ' + c.id)}")
        out.append("    vars:")
        out.append(f"      messages: {json.dumps(c.request.get('messages', []), ensure_ascii=False)}")
        k = kind(c.output)
        out.append("    assert:")
        if k == "json":
            out.append("      - type: is-json")
        elif k in ("number", "label"):
            out.append(f"      - type: equals\n        value: {_q(c.output.strip())}")
        else:
            out.append(f"      - type: similar\n        value: {_q(c.output[:2000])}\n        threshold: 0.75")
    return "\n".join(out) + "\n"
