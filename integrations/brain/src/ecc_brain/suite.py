"""Measure the brain on tasks it has not seen, graded by tests it never sees."""

import time
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from .graph import Worker, build_brain
from .redact import redact
from .review import Reviewer
from .runlog import RunLog
from .sandbox import GuardedSandbox
from .workspace import Workspace


@dataclass(frozen=True)
class SuiteCase:
    name: str
    task: str
    check: str
    grade: str
    group: str = "held-out"
    project: dict[str, bytes] = field(default_factory=dict, repr=False)
    hidden: dict[str, bytes] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class Result:
    name: str
    group: str
    passed: bool  # the hidden grade agreed
    claimed: bool  # the brain called it done: its check passed and its reviewer had no doubts
    attempts: int
    seconds: float
    stopped: str = ""
    error: str = ""


class _GivenLessons:
    """Stands in for the lesson book, so a measurement neither reads nor teaches the real one."""

    def __init__(self, texts: Sequence[str]):
        self._texts = list(texts)

    def recall(self, _task: str) -> list[str]:
        return self._texts

    def propose(self, _text: str, *, source: str) -> None:
        pass


def _files(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }


def load_suite(root: Path) -> list[SuiteCase]:
    """Each case is a folder: ``case.toml``, ``project/`` and ``hidden/``."""
    cases = []
    for file in sorted(root.glob("*/case.toml")):
        facts = tomllib.loads(file.read_text())
        missing = {"task", "check", "grade"} - facts.keys()
        if missing:
            raise ValueError(f"{file}: missing {', '.join(sorted(missing))}")
        folder = file.parent
        cases.append(
            SuiteCase(
                folder.name,
                **facts,
                project=_files(folder / "project"),
                hidden=_files(folder / "hidden"),
            )
        )
    if not cases:
        raise ValueError(f"no cases in {root}")
    return cases


def run_case(
    case: SuiteCase,
    sandbox: GuardedSandbox,
    worker: Worker,
    *,
    inside: str = "/sandbox/project",
    lessons: Sequence[str] = (),
    attempts: int = 1,
    log: RunLog | None = None,
    review: Reviewer | None = None,
) -> Result:
    began = time.monotonic()
    out: dict[str, Any] = {}
    error = ""
    try:
        brain = build_brain(
            worker=worker,
            sandbox=sandbox,
            lessons=_GivenLessons(lessons),
            checkpointer=InMemorySaver(),
            workspace=Workspace(dict(case.project), inside),
            max_attempts=attempts,
            log=log,
            review=review,
        )
        start = {"task": case.task, "check": f"cd {inside} && {case.check}"}
        out = brain.invoke(start, {"configurable": {"thread_id": case.name}})
    except Exception as problem:  # noqa: BLE001 - one broken case must not end the measurement
        error = redact(f"{type(problem).__name__}: {problem}")[:500]
    # Written after the agent has finished, over anything it left with the same name.
    placed = sandbox.upload_files([(f"{inside}/{n}", d) for n, d in case.hidden.items()])
    graded = sandbox.execute(f"cd {inside} && {case.grade}")
    result = Result(
        name=case.name,
        group=case.group,
        passed=not error and not any(p.error for p in placed) and graded.exit_code == 0,
        claimed=out.get("status") == "passed" and not out.get("doubts"),
        attempts=out.get("attempts", 0),
        seconds=round(time.monotonic() - began, 1),
        stopped=out.get("stopped", ""),
        error=error,
    )
    if log:
        log.event("grade", case=case.name, passed=result.passed, output=graded.output[-1000:])
    return result


def score(results: Sequence[Result]) -> dict[str, float]:
    passed = sum(r.passed for r in results)
    return {
        "cases": len(results),
        "passed": passed,
        "false_passes": sum(r.claimed and not r.passed for r in results),
        "rate": round(passed / len(results), 3) if results else 0.0,
    }
