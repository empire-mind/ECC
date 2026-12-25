"""The brain: recall, act, verify, ask a person, learn. LangGraph saves each step."""

import base64
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from .budget import BudgetSpentError
from .lessons import LessonBook
from .redact import redact, redact_tree
from .review import Finished, Reviewer
from .runlog import RunLog
from .sandbox import GuardedSandbox
from .workspace import Workspace

_FEEDBACK_LIMIT = 4000
_IN_CIRCLES = "The agent ran out of steps before it finished. Take a more direct route."
_BROKEN_REPLY = "The model's reply was broken, so the agent stopped before it finished."
_UNFINISHED = (_IN_CIRCLES, _BROKEN_REPLY)
_DOUBTED = """The check passes, but a reviewer thinks this is still wrong:
{doubts}
Try each point by running the code. Fix the real ones and leave the rest as it is."""


class ModelFailedError(Exception):
    """The model server could not use the model's reply. Another try may go better."""


@dataclass(frozen=True)
class WorkOrder:
    task: str
    check: str
    lessons: list[str]
    feedback: str
    attempt: int = 1
    notes: list[str] = field(default_factory=list)


Worker = Callable[[WorkOrder], str]


class BrainState(TypedDict, total=False):
    task: str
    check: str
    lessons: list[str]
    notes: list[str]
    attempts: int
    report: str
    feedback: str
    setback: str  # what the last attempt that fell short was told, kept for the lesson
    status: Literal["passed", "failed"]
    stopped: str
    doubts: str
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
    log: RunLog | None = None,
    review: Reviewer | None = None,
    notes: Callable[[str], list[str]] | None = None,
) -> CompiledStateGraph:
    """Build the graph.

    ``workspace`` is the project to work on. Its changes are saved after each attempt, so a run
    that loses its sandbox or its process carries on in a new one.

    ``protected`` holds the caller's own copy of the files the check depends on. They are put
    back before every check, so a worker cannot pass by weakening its tests.

    ``review`` looks at work that passed its check. A doubt sends it back while attempts remain,
    and is otherwise reported beside the result.

    ``notes`` finds what other agents saved about the task. The worker is told they are unproven.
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
            "notes": notes(state["task"]) if notes else [],
            "attempts": 0,
            "feedback": "",
            "setback": "",
            "stopped": "",
            "doubts": "",
            "pending": [],
            "approved": [],
        }

    def act(state: BrainState) -> BrainState:
        same_place(state)
        attempt, stopped = state["attempts"] + 1, ""
        feedback = state["feedback"]
        if state["doubts"] in _UNFINISHED:
            feedback = state["doubts"]
        elif state["doubts"]:
            feedback = _DOUBTED.format(doubts=state["doubts"])
        order = WorkOrder(
            redact(state["task"]),
            redact(state["check"]),
            state["lessons"],
            feedback,
            attempt,
            state["notes"],
        )
        try:
            report = redact(worker(order))
        except GraphRecursionError:
            report = _IN_CIRCLES
        except ModelFailedError:
            report = _BROKEN_REPLY
        except BudgetSpentError as error:
            report = stopped = str(error)
        asked = [r for r in sandbox.take_requests() if r not in state["pending"]]
        return {
            "report": report,
            "sandbox_id": sandbox.id,
            "changes": workspace.save_changes(sandbox) if workspace else {},
            "attempts": attempt,
            "stopped": stopped,
            "pending": [*state["pending"], *asked],
        }

    def verify(state: BrainState) -> BrainState:
        same_place(state)
        restored = sandbox.upload_files(list((protected or {}).items()))
        if any(r.error for r in restored):
            return {"status": "failed", "feedback": "the protected check files are not writable"}
        result = sandbox.execute(state["check"])
        passed = result.exit_code == 0
        if log:
            log.event("check", attempt=state["attempts"], passed=passed)
        feedback = "" if passed else result.output[-_FEEDBACK_LIMIT:]
        unfinished = state["report"] if state["report"] in _UNFINISHED else ""
        if not passed and unfinished:
            feedback = f"{unfinished}\n{feedback}"
        # The check may have passed before any work was done, so that alone is not enough here.
        seen = {"doubts": unfinished if passed else ""}
        if passed and not unfinished and review and workspace:
            seen = look_again(state)
        return {
            "setback": feedback or seen["doubts"] or state["setback"],
            "sandbox_id": sandbox.id,
            "status": "passed" if passed else "failed",
            "feedback": feedback,
            **seen,
        }

    def look_again(state: BrainState) -> BrainState:
        changed = {n: base64.b64decode(d) for n, d in state["changes"].items() if d is not None}
        done = Finished(
            state["task"],
            workspace.collect_patch(sandbox),
            {n: d.decode(errors="replace") for n, d in changed.items()},
            state["lessons"],
        )
        try:
            doubts = review(done)
        except BudgetSpentError as error:
            return {"doubts": f"This was not reviewed: {error}", "stopped": str(error)}
        if log:
            log.event("review", attempt=state["attempts"], doubts=doubts)
        return {"doubts": doubts}

    def after_verify(state: BrainState) -> str:
        more = state["attempts"] < max_attempts and not state["stopped"]
        if state["status"] == "failed":
            return "act" if more else "learn"
        if state["doubts"] and more:
            return "act"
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
            try:
                text = reflect(state).strip()
            except BudgetSpentError:
                return {}  # the work matters more than the lesson
            if text:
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
