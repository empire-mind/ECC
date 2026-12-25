"""Ask one gateway for a role. The gateway, not this code, decides which model serves it."""

import os
from urllib.parse import urlsplit

from langchain_openai import ChatOpenAI
from pydantic import SecretStr

ROLES = ("reason", "fast", "local-private")


def model_for(role: str) -> ChatOpenAI:
    if role not in ROLES:
        raise ValueError(f"ask for a role ({', '.join(ROLES)}), not a model name")
    url = os.environ.get("BRAIN_GATEWAY_URL")
    if not url:
        raise RuntimeError("set BRAIN_GATEWAY_URL to an OpenAI-compatible gateway")
    parts = urlsplit(url)
    if parts.scheme != "https" and parts.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("a gateway on another machine must use https")
    # Some models refuse a request that sets this, so it is sent only when asked for.
    temperature = os.environ.get("BRAIN_TEMPERATURE")
    return ChatOpenAI(
        model=role,
        base_url=url,
        api_key=SecretStr(os.environ.get("BRAIN_GATEWAY_KEY") or "none"),
        use_responses_api=False,
        temperature=float(temperature) if temperature else None,
        timeout=600,
    )
