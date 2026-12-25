"""Ask one gateway for a role. The gateway, not this code, decides which model serves it."""

import os
from urllib.parse import urlsplit

from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from .spend import SpendRules, capped_model

ROLES = ("reason", "fast", "local-private")


def model_for(role: str) -> ChatOpenAI:
    if role not in ROLES:
        raise ValueError(f"ask for a role ({', '.join(ROLES)}), not a model name")
    url = os.environ.get("BRAIN_GATEWAY_URL")
    if not url:
        raise RuntimeError("set BRAIN_GATEWAY_URL to an OpenAI-compatible gateway")
    parts = urlsplit(url)
    here = parts.hostname in {"127.0.0.1", "localhost", "::1"}
    if parts.scheme != "https" and not here:
        raise ValueError("a gateway on another machine must use https")
    rules = SpendRules.from_env()
    if not here and not rules:
        raise RuntimeError("set BRAIN_SPEND_LIMIT_USD before using a model on another machine")
    # Some models refuse a request that sets this, so it is sent only when asked for.
    temperature = os.environ.get("BRAIN_TEMPERATURE")
    settings = {
        # Only for an endpoint that knows model names and not roles.
        "model": os.environ.get(f"BRAIN_MODEL_{role.upper().replace('-', '_')}") or role,
        "base_url": url,
        "api_key": SecretStr(os.environ.get("BRAIN_GATEWAY_KEY") or "none"),
        "use_responses_api": False,
        "temperature": float(temperature) if temperature else None,
        "timeout": 600,
    }
    return capped_model(rules, **settings) if rules else ChatOpenAI(**settings)
