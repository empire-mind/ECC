"""Learning: a lesson counts only when it improves held-out results and a person agrees."""

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace

from langgraph.store.base import BaseStore

from .redact import redact

_NAMESPACE = ("ecc_brain", "lessons")


class NotProvenError(RuntimeError):
    """The lesson has not beaten the baseline on held-out cases."""


@dataclass(frozen=True)
class Lesson:
    text: str
    source: str
    status: str = "quarantined"  # quarantined -> proven -> active
    approved_by: str = ""


@dataclass(frozen=True)
class Case:
    """A task the brain has not learned from. ``run`` gets lessons and says if it passed."""

    name: str
    run: Callable[[list[str]], bool]


@dataclass(frozen=True)
class Report:
    before: float
    after: float
    regressed: list[str]
    wins: float  # extra passes, counted over every case and trial
    needed: int = 1

    @property
    def proven(self) -> bool:
        return self.wins >= self.needed and not self.regressed


class LessonBook:
    """Works on any LangGraph store: SQLite on one machine, Postgres with vectors later."""

    def __init__(self, store: BaseStore):
        self._store = store

    def _get(self, key: str) -> Lesson:
        item = self._store.get(_NAMESPACE, key)
        if item is None:
            raise KeyError(key)
        return Lesson(**item.value)

    def _put(self, key: str, lesson: Lesson) -> None:
        self._store.put(_NAMESPACE, key, asdict(lesson))

    def all(self) -> list[Lesson]:
        return [Lesson(**i.value) for i in self._store.search(_NAMESPACE, limit=1000)]

    def keys(self) -> dict[str, Lesson]:
        return {i.key: Lesson(**i.value) for i in self._store.search(_NAMESPACE, limit=1000)}

    def propose(self, text: str, *, source: str) -> str:
        text = redact(text.strip())
        key = hashlib.sha256(text.encode()).hexdigest()[:12]
        if self._store.get(_NAMESPACE, key) is None:
            self._put(key, Lesson(text, redact(source)))
        return key

    def recall(self, task: str, limit: int = 5) -> list[str]:
        items = self._store.search(_NAMESPACE, query=task, filter={"status": "active"}, limit=limit)
        return [i.value["text"] for i in items]

    def evaluate(
        self, key: str, cases: Sequence[Case], *, trials: int = 3, needed: int = 1
    ) -> Report:
        """Run every case with and without the lesson. ``needed`` is the extra passes to ask for."""
        lesson = self._get(key)
        base = [x.text for x in self.all() if x.status == "active" and x.text != lesson.text]

        def score(lessons: list[str]) -> list[float]:
            return [sum(c.run(lessons) for _ in range(trials)) / trials for c in cases]

        before, after = score(base), score([*base, lesson.text])
        report = Report(
            before=sum(before) / len(cases),
            after=sum(after) / len(cases),
            regressed=[c.name for c, b, a in zip(cases, before, after, strict=True) if a < b],
            wins=round((sum(after) - sum(before)) * trials),
            needed=needed,
        )
        self._put(key, replace(lesson, status="proven" if report.proven else "quarantined"))
        return report

    def promote(self, key: str, *, approved_by: str) -> None:
        lesson = self._get(key)
        if lesson.status != "proven":
            raise NotProvenError(key)
        if not approved_by.strip():
            raise ValueError("a named person must approve a lesson")
        self._put(key, replace(lesson, status="active", approved_by=approved_by))
