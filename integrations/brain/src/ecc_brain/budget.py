"""A run stops when it has used its time or its tokens, whatever the agent wants."""

import time
from collections.abc import Callable
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from .runlog import RunLog


class BudgetSpentError(RuntimeError):
    """The run has used all the time or tokens it was given."""


class Budget(BaseCallbackHandler):
    """Attach to model calls. It counts them, logs them, and refuses the one after the limit."""

    raise_error = True  # without this LangChain only logs what a callback raises
    run_inline = True

    def __init__(
        self,
        *,
        max_tokens: int | None = None,
        max_seconds: float | None = None,
        log: RunLog | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.tokens = 0
        self._max_tokens, self._max_seconds = max_tokens, max_seconds
        self._log, self._clock, self._began = log, clock, clock()
        self._open: dict[UUID, float] = {}

    def check(self) -> None:
        if self._max_tokens is not None and self.tokens >= self._max_tokens:
            raise BudgetSpentError(f"token limit reached ({self.tokens} used)")
        if self._max_seconds is not None and self._clock() - self._began >= self._max_seconds:
            raise BudgetSpentError(f"time limit reached ({self._max_seconds:.0f} seconds)")

    def on_chat_model_start(self, *_: Any, run_id: UUID, **__: Any) -> None:
        self.check()
        self._open[run_id] = self._clock()

    def on_llm_error(self, *_: Any, run_id: UUID, **__: Any) -> None:
        self._open.pop(run_id, None)

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **_: Any) -> None:
        message = getattr(response.generations[0][0], "message", None)
        usage = getattr(message, "usage_metadata", None) or {}
        tokens_in, tokens_out = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
        self.tokens += tokens_in + tokens_out
        now = self._clock()
        if self._log:
            self._log.event(
                "model",
                model=getattr(message, "response_metadata", {}).get("model_name", ""),
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                seconds=round(now - self._open.pop(run_id, now), 2),
            )
