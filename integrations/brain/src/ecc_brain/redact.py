"""Mask secrets in text before it reaches a model, a checkpoint, a lesson or a log."""

import os
import re
from collections.abc import Mapping
from typing import Any

MASK = "[REDACTED]"

_NAME = (
    r"[\w.-]*(?:api[_-]?key|access[_-]?key|private[_-]?key|gateway[_-]?key|secret|token"
    r"|passwd|password|passphrase|credentials?)"
)
_UPPER = (
    r"(?:API_?KEY|ACCESS_KEY|PRIVATE_KEY|SECRET|TOKEN|PASSWD|PASSWORD|PASSPHRASE|CREDENTIALS?)"
    r"[A-Z_0-9]*"
)
_QUOTED = r"""(?:"[^"\n]+"|'[^'\n]+')"""
_WORD = r"""[^\s"'&|;,()\[\]{}<>]"""
# Unquoted source code is full of `token=token`; a real value nearly always has a digit.
_OPAQUE = rf"(?=[^\s]*\d){_WORD}{{6,}}(?![(\[])"

_KEY_SHAPES = [
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S
    ),
    re.compile(
        r"\b(?:github_pat_|gh[pousr]_|sk-|xox[a-z]-|ops_|glpat-|npm_|hf_|lin_api_|ntn_)"
        r"(?=[\w-]*\d)[\w-]{16,}"
    ),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\bAIza[\w-]{30,}"),
    re.compile(r"\beyJ[\w-]+\.eyJ[\w-]+\.[\w-]+"),
]
_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(://[^\s/:@]*:)[^\s/@]+(@)"), rf"\1{MASK}\2"),
    (
        re.compile(
            r"(\bauthorization[\"']?\s*[:=]\s*[\"']?(?:bearer|basic|token)?\s*)[^\s\"']+", re.I
        ),
        rf"\1{MASK}",
    ),
    # SHELL_STYLE=value: any value at all, because this is how keys reach a command line
    (re.compile(rf"((?<![\w-])[A-Z_0-9]*{_UPPER}=)(?:{_QUOTED}|{_WORD}+(?![(\[]))"), rf"\1{MASK}"),
    # name="value", "name": "value"
    (re.compile(rf"((?<![\w-]){_NAME}[\"']?\s*(?:=|:)\s*){_QUOTED}", re.I), rf"\1{MASK}"),
    # name=opaque1, name: opaque1
    (re.compile(rf"((?<![\w-]){_NAME}[\"']?\s*(?:=|:)\s*){_OPAQUE}", re.I), rf"\1{MASK}"),
    # --name value and --name=value
    (re.compile(rf"(--{_NAME}(?:=|\s+))(?:{_QUOTED}|{_WORD}+)", re.I), rf"\1{MASK}"),
]
_SECRET_ENV = re.compile(rf"^{_NAME}$|^.*_PAT$", re.I)


def _environment_secrets() -> list[str]:
    values = {v for k, v in os.environ.items() if _SECRET_ENV.match(k) and len(v) >= 8}
    return sorted(values, key=len, reverse=True)


def has_key(text: str) -> bool:
    """True when ``text`` holds something with the exact shape of a real key."""
    return any(p.search(text) for p in _KEY_SHAPES) or any(
        value in text for value in _environment_secrets()
    )


def redact(text: str) -> str:
    """Return ``text`` with anything that looks like a secret replaced by ``MASK``."""
    for value in _environment_secrets():
        text = text.replace(value, MASK)
    for pattern in _KEY_SHAPES:
        text = pattern.sub(MASK, text)
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text


def redact_tree(value: Any) -> Any:
    """Apply :func:`redact` to every string inside plain containers and errors."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Mapping):
        return {redact_tree(k): redact_tree(v) for k, v in value.items()}
    if type(value) in (list, tuple, set):
        return type(value)(redact_tree(v) for v in value)
    if isinstance(value, BaseException):
        return redact(repr(value))
    return value


def env_for_children() -> dict[str, str]:
    """The environment for a program the brain starts. The model key is for the brain alone."""
    return {name: value for name, value in os.environ.items() if name != "BRAIN_GATEWAY_KEY"}
