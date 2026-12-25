"""The brain: recall, act, verify, ask a person, learn. LangGraph saves each step."""

import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from .lessons import LessonBook
from .redact import redact, redact_tree
from .sandbox import GuardedSandbox
from .workspace import Workspace

_FEEDBACK_LIMIT = 4000


@dataclass(frozen=True)
class WorkOrder:
    task: str
    check: str
    lessons: list[str]
    feedback: str


Worker = Callable[[WorkOrder], str]


class BrainState(TypedDict, total=False):
    task: str
    check: str
    lessons: list[str]
    attempts: int
    report: str
    feedback: str
    status: Literal["passed", "failed"]
    pending: list[dict[str, str]]
    approved: list[dict[str, str]]
    sandbox_id: str
    changes: dict[str, str | None]


class RedactingSerializer(JsonPlusSerializer):
    """Everything LangGraph writes to disk passes through here, so secrets stop here."""

    def dumps_typed(self, obj: Any) -> tuple[str, bytes]:
        return super().dumps_typed(redact_tree(obj))


@contextmanager
def open_checkpoints(path: Path | str) -> Iterator[SqliteSaver]:
    connection = sqlite3.connect(path, check_same_thread=False)
    try:
        yield SqliteSaver(connection, serde=RedactingSerializer())
    finally:
        connection.close()


def build_brain(
    *,
    worker: Worker,
    sandbox: GuardedSandbox,
    lessons: LessonBook,
    checkpointer: BaseCheckpointSaver,
    reflect: Callable[[BrainState], str] | None = None,
    workspace: Workspace | None = None,
    protected: Mapping[str, bytes] | None = None,
    max_attempts: int = 2,
) -> CompiledStateGraph:
    """Build the graph.

    ``workspace`` is the project to work on. Its changes are saved after each attempt, so a run
    that loses its sandbox or its process carries on in a new one.

    ``protected`` holds the caller's own copy of the files the check depends on. They are put
    back before every check, so a worker cannot pass by weakening its tests.
    """

    def same_place(state: BrainState) -> None:
        if workspace and state["sandbox_id"] != sandbox.id:
            workspace.restore(sandbox, state["changes"])

    def recall(state: BrainState) -> BrainState:
        if workspace:
            workspace.send(sandbox)
        return {
            "sandbox_id": sandbox.id,
            "changes": {},
            "lessons": lessons.recall(state["task"]),
            "attempts": 0,
            "feedback": "",
            "pending": [],
            "approved": [],
        }

    def act(state: BrainState) -> BrainState:
        same_place(state)
        order = WorkOrder(
            redact(state["task"]), redact(state["check"]), state["lessons"], state["feedback"]
        )
        report = redact(worker(order))
        asked = [r for r in sandbox.take_requests() if r not in state["pending"]]
        return {
            "report": report,
            "sandbox_id": sandbox.id,
            "changes": workspace.save_changes(sandbox) if workspace else {},
            "attempts": state["attempts"] + 1,
            "pending": [*state["pending"], *asked],
        }

    def verify(state: BrainState) -> BrainState:
        same_place(state)
        restored = sandbox.upload_files(list((protected or {}).items()))
        if any(r.error for r in restored):
            return {"status": "failed", "feedback": "the protected check files are not writable"}
        result = sandbox.execute(state["check"])
        return {
            "sandbox_id": sandbox.id,
            "status": "passed" if result.exit_code == 0 else "failed",
            "feedback": "" if result.exit_code == 0 else result.output[-_FEEDBACK_LIMIT:],
        }

    def after_verify(state: BrainState) -> str:
        if state["status"] == "failed":
            return "act" if state["attempts"] < max_attempts else "learn"
        return "ask_person" if state["pending"] else "learn"

    def ask_person(state: BrainState) -> BrainState:
        answer = interrupt(
            {"question": "Approve any of these outward actions?", "actions": state["pending"]}
        )
        chosen = answer.get("approved") if isinstance(answer, dict) else None
        chosen = chosen if isinstance(chosen, list) else []
        # The brain holds no credentials, so approved actions are handed back, not run here.
        return {"approved": [a for i, a in enumerate(state["pending"]) if i in chosen]}

    def learn(state: BrainState) -> BrainState:
        if reflect and (state["attempts"] > 1 or state["status"] == "failed"):
            if text := reflect(state).strip():
                lessons.propose(text, source=state["task"][:200])
        return {}

    graph = StateGraph(BrainState)
    for node in (recall, act, verify, ask_person, learn):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "recall")
    graph.add_edge("recall", "act")
    graph.add_edge("act", "verify")
    graph.add_conditional_edges("verify", after_verify, ["act", "ask_person", "learn"])
    graph.add_edge("ask_person", "learn")
    graph.add_edge("learn", END)
    return graph.compile(checkpointer=checkpointer)
