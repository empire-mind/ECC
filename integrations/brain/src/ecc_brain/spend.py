"""One spending limit for every run on this machine. It counts money before it is spent."""

import json
import math
import os
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, DefaultHttpxClient

from .budget import BudgetSpentError

MAX_OUTPUT_TOKENS = 16_384
# A server adds its own instructions for tools, which the request does not show.
_UNSEEN_INPUT_TOKENS = 2_000
_MILLION = 1_000_000


_STOPPED = "spending limit"


class SpendLimitError(BudgetSpentError):
    """The next model call might cost more than is left."""


def ended_by_limit(stopped: str) -> bool:
    """True when this is why a run stopped. Such a run says nothing about the brain's skill."""
    return stopped.startswith(_STOPPED)


class SpendLedger:
    """What has been spent, kept on disk so that a new run or a crash does not reset it."""

    def __init__(self, path: Path):
        self._path = path

    @classmethod
    def default(cls) -> "SpendLedger":
        """The same file whatever ``--state`` says, so another state folder is not a new limit."""
        return cls(Path.home() / ".ecc-brain" / "spend.db")

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        connection = sqlite3.connect(self._path, timeout=30, isolation_level=None)
        try:
            connection.execute("BEGIN IMMEDIATE")  # one run at a time decides what still fits
            connection.execute(
                "CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, at REAL, usd REAL)"
            )
            yield connection
            connection.execute("COMMIT")
        finally:
            connection.close()

    @staticmethod
    def _total(connection: sqlite3.Connection) -> float:
        return connection.execute("SELECT COALESCE(SUM(usd), 0) FROM calls").fetchone()[0]

    def spent(self) -> float:
        with self._open() as connection:
            return self._total(connection)

    def reserve(self, usd: float, *, limit: float) -> int:
        """Charge the most a call can cost, before it is sent."""
        with self._open() as connection:
            spent = self._total(connection)
            if spent + usd > limit:
                raise SpendLimitError(
                    f"{_STOPPED} reached (US${spent:.2f} of US${limit:.2f} used, "
                    f"and the next call could cost US${usd:.2f})"
                )
            row = connection.execute(
                "INSERT INTO calls (at, usd) VALUES (?, ?)", (time.time(), usd)
            )
            return row.lastrowid

    def settle(self, call: int, usd: float) -> None:
        """Replace the reserved amount with what the call did cost."""
        with self._open() as connection:
            connection.execute("UPDATE calls SET usd = ? WHERE id = ?", (usd, call))


@dataclass(frozen=True)
class SpendRules:
    """US dollars: the limit, and the price of a million tokens in and out."""

    limit: float
    price_in: float
    price_out: float

    @classmethod
    def from_env(cls) -> "SpendRules | None":
        if not os.environ.get("BRAIN_SPEND_LIMIT_USD"):
            return None
        return cls(*map(_amount, ("BRAIN_SPEND_LIMIT_USD", "BRAIN_PRICE_IN", "BRAIN_PRICE_OUT")))

    def cost(self, tokens_in: int, tokens_out: int) -> float:
        return (tokens_in * self.price_in + tokens_out * self.price_out) / _MILLION


def _amount(name: str) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and value > 0):
        raise RuntimeError(f"{name} must be an amount in US dollars above zero")
    return value


class _CountingClient(DefaultHttpxClient):
    """Sits where requests leave the process, so the client's own retries are counted too."""

    def __init__(self, rules: SpendRules, ledger: SpendLedger, **kwargs: Any):
        super().__init__(**kwargs)
        self._rules, self._ledger = rules, ledger

    def send(self, request: httpx2.Request, **kwargs: Any) -> httpx2.Response:
        body = json.loads(request.content)
        output = body.get("max_completion_tokens") or body.get("max_tokens")
        if not output or body.get("stream"):
            raise SpendLimitError(f"{_STOPPED}: this call has no known highest price")
        # A token is at least one byte, so the size of the request is more than its tokens.
        most = self._rules.cost(len(request.content) + _UNSEEN_INPUT_TOKENS, output)
        call = self._ledger.reserve(most, limit=self._rules.limit)
        try:
            response = super().send(request, **kwargs)
        except (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout):
            self._ledger.settle(call, 0)  # nothing was sent
            raise
        # After any other failure the server may still bill the call, so the charge stays.
        if 400 <= response.status_code < 500:
            self._ledger.settle(call, 0)
        elif response.status_code == 200:
            response.read()
            self._settle(call, response.json)
        return response

    def _settle(self, call: int, read: Callable[[], Any]) -> None:
        try:
            usage = read()["usage"]
            usd = self._rules.cost(int(usage["prompt_tokens"]), int(usage["completion_tokens"]))
        except (ValueError, KeyError, TypeError):
            return  # no bill to read, so the highest price stands
        self._ledger.settle(call, usd)


class CappedChatOpenAI(ChatOpenAI):
    """Reports the limit as the limit. The client would otherwise call it a connection error."""

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return super()._generate(*args, **kwargs)
        except APIConnectionError as error:
            if isinstance(error.__cause__, SpendLimitError):
                raise error.__cause__ from None
            raise

    async def _agenerate(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError("async calls are not counted, so they are refused")


def capped_model(rules: SpendRules, **kwargs: Any) -> ChatOpenAI:
    return CappedChatOpenAI(
        **kwargs,
        max_completion_tokens=MAX_OUTPUT_TOKENS,
        disable_streaming=True,
        http_client=_CountingClient(
            rules, SpendLedger.default(), timeout=kwargs.get("timeout"), follow_redirects=False
        ),
    )
