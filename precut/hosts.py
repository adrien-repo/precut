"""How to reach each host: SDK, base URL, API-key env var, OpenRouter slug.

Shared with promptquote.

All of these are OpenAI-compatible except Anthropic's native API. Edit or
extend at runtime with `register(...)` if a host moves.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Host:
    key: str             # internal key (matches the price catalog)
    label: str
    sdk: str             # "openai" | "anthropic"
    base_url: str | None # None = the SDK's default
    env: str             # API key environment variable
    openrouter: str | None = None  # provider slug on OpenRouter (for via="openrouter")

    def has_key(self) -> bool:
        return bool(os.environ.get(self.env))


HOSTS: dict[str, Host] = {h.key: h for h in [
    Host("openai", "OpenAI", "openai", None, "OPENAI_API_KEY", "openai"),
    Host("anthropic", "Anthropic", "anthropic", None, "ANTHROPIC_API_KEY", "anthropic"),
    Host("gemini", "Google", "openai", "https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY", "google-ai-studio"),
    Host("nebius", "Nebius", "openai", "https://api.tokenfactory.nebius.com/v1/", "NEBIUS_API_KEY", "nebius"),
    Host("openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    Host("together_ai", "Together", "openai", "https://api.together.xyz/v1", "TOGETHER_API_KEY", "together"),
    Host("fireworks_ai", "Fireworks", "openai", "https://api.fireworks.ai/inference/v1", "FIREWORKS_API_KEY", "fireworks"),
    Host("groq", "Groq", "openai", "https://api.groq.com/openai/v1", "GROQ_API_KEY", "groq"),
    Host("deepinfra", "DeepInfra", "openai", "https://api.deepinfra.com/v1/openai", "DEEPINFRA_API_KEY", "deepinfra"),
    Host("cerebras", "Cerebras", "openai", "https://api.cerebras.ai/v1", "CEREBRAS_API_KEY", "cerebras"),
    Host("sambanova", "SambaNova", "openai", "https://api.sambanova.ai/v1", "SAMBANOVA_API_KEY", "sambanova"),
    Host("novita", "Novita", "openai", "https://api.novita.ai/openai", "NOVITA_API_KEY", "novita"),
    Host("hyperbolic", "Hyperbolic", "openai", "https://api.hyperbolic.xyz/v1", "HYPERBOLIC_API_KEY", "hyperbolic"),
    Host("mistral", "Mistral", "openai", "https://api.mistral.ai/v1", "MISTRAL_API_KEY", "mistral"),
    Host("xai", "xAI", "openai", "https://api.x.ai/v1", "XAI_API_KEY", "xai"),
    Host("deepseek", "DeepSeek", "openai", "https://api.deepseek.com", "DEEPSEEK_API_KEY", "deepseek"),
]}

ALIASES = {"together": "together_ai", "fireworks": "fireworks_ai", "google": "gemini",
           "nebius-token-factory": "nebius", "tokenfactory": "nebius", "x-ai": "xai"}


def resolve(name: str) -> str:
    n = name.strip().lower()
    return ALIASES.get(n, n)


def register(host: Host) -> None:
    HOSTS[host.key] = host


