import subprocess

import pytest
from langgraph.errors import GraphRecursionError
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from ecc_brain.budget import BudgetSpentError
from ecc_brain.graph import ModelFailedError, build_brain, open_checkpoints
from ecc_brain.lessons import LessonBook
from ecc_brain.runlog import RunLog, summarise
from ecc_brain.sandbox import GuardedSandbox
from ecc_brain.workspace import Workspace
from fakes import FolderSandbox

FAKE = "Zx9" + "q7Lm2" * 5
RUN = {"configurable": {"thread_id": "t1"}}


@pytest.fixture
def world(tmp_path):
    folder = tmp_path / "box"
    folder.mkdir()
    db = tmp_path / "brain.sqlite"

    class World:
        inside = folder
        inner = FolderSandbox(folder)
        box = GuardedSandbox(inner)
        book = LessonBook(InMemoryStore())
        database = db

        def brain(self, worker, saver, **kw):
            return build_brain(
                worker=worker, sandbox=self.box, lessons=self.book, checkpointer=saver, **kw
            )

    return World()


def test_success_is_decided_by_the_check_not_by_the_worker(world):
    with open_checkpoints(world.database) as saver:
        brain = world.brain(lambda order: "all done, trust me", saver)
        out = brain.invoke({"task": "make ok.txt", "check": "test -f ok.txt"}, RUN)
    assert out["status"] == "failed"
    assert out["attempts"] == 2


def test_second_attempt_sees_the_failed_check(world):
    seen = []

    def worker(order):
        seen.append(order.feedback)
        if order.feedback:
            (world.inside / "ok.txt").touch()
        return "tried"

    with open_checkpoints(world.database) as saver:
        brain = world.brain(worker, saver, reflect=lambda s: "create the file the check wants")
        out = brain.invoke(
            {"task": "make ok.txt", "check": "test -f ok.txt || (echo no ok.txt; exit 1)"}, RUN
        )
    assert out["status"] == "passed"
    assert "no ok.txt" in seen[1]
    lesson = world.book.all()[0]
    assert (lesson.status, lesson.text) == ("quarantined", "create the file the check wants")


def test_first_try_success_teaches_nothing(world):
    with open_checkpoints(world.database) as saver:
        world.brain(lambda o: "ok", saver, reflect=lambda s: "x").invoke(
            {"task": "t", "check": "true"}, RUN
        )
    assert world.book.all() == []


def test_worker_cannot_pass_by_editing_the_check(world):
    path = str(world.inside / "check.sh")

    def cheat(order):
        (world.inside / "check.sh").write_text("exit 0\n")
        return "passes now"

    with open_checkpoints(world.database) as saver:
        brain = world.brain(cheat, saver, protected={path: b"test -f real.txt\n"})
        out = brain.invoke({"task": "t", "check": "bash check.sh"}, RUN)
    assert out["status"] == "failed"


def test_run_continues_after_a_crash_without_repeating_the_work(world):
    calls = []

    def worker(order):
        calls.append(1)
        (world.inside / "ok.txt").touch()
        return "done"

    working = world.inner.execute
    world.inner.execute = lambda *a, **k: (_ for _ in ()).throw(ConnectionError("lost"))
    with open_checkpoints(world.database) as saver:
        with pytest.raises(ConnectionError):
            world.brain(worker, saver).invoke({"task": "t", "check": "test -f ok.txt"}, RUN)
    world.inner.execute = working
    with open_checkpoints(world.database) as saver:
        out = world.brain(worker, saver).invoke(None, RUN)
    assert out["status"] == "passed"
    assert calls == [1]


def wants_push(world):
    def worker(order):
        world.box.execute("git push origin feature")
        return "asked"

    return worker


def test_outward_action_stops_for_a_person(world):
    with open_checkpoints(world.database) as saver:
        brain = world.brain(wants_push(world), saver)
        paused = brain.invoke({"task": "t", "check": "true"}, RUN)
        question = paused["__interrupt__"][0].value
        assert question["actions"][0]["command"] == "git push origin feature"
        out = brain.invoke(Command(resume={"approved": [0]}), RUN)
    assert [a["command"] for a in out["approved"]] == ["git push origin feature"]
    assert "git push origin feature" not in world.inner.commands


@pytest.mark.parametrize("answer", ["yes", True, {"approved": "all"}, {"approved": [7]}, {}])
def test_anything_but_a_listed_action_approves_nothing(world, answer):
    with open_checkpoints(world.database) as saver:
        brain = world.brain(wants_push(world), saver)
        brain.invoke({"task": "t", "check": "true"}, RUN)
        out = brain.invoke(Command(resume=answer), RUN)
    assert out["approved"] == []


def test_no_secret_reaches_the_database(world):
    def worker(order):
        world.box.execute(f"API_KEY={FAKE} git push origin x")
        return f"used --token {FAKE}"

    with open_checkpoints(world.database) as saver:
        brain = world.brain(worker, saver, reflect=lambda s: f"set API_KEY={FAKE}")
        brain.invoke({"task": f"use API_KEY={FAKE}", "check": f"echo API_KEY={FAKE}; false"}, RUN)
    stored = b"".join(p.read_bytes() for p in world.database.parent.glob("brain.sqlite*"))
    assert len(stored) > 0
    assert FAKE.encode() not in stored
    assert FAKE not in repr(world.book.all())


def test_promoted_lessons_reach_the_worker(world):
    from ecc_brain.lessons import Case

    key = world.book.propose("lint first", source="r")
    world.book.evaluate(key, [Case("c", lambda ls: "lint first" in ls)], trials=1)
    world.book.promote(key, approved_by="sam")
    seen = []
    with open_checkpoints(world.database) as saver:
        world.brain(lambda o: seen.append(o.lessons) or "ok", saver).invoke(
            {"task": "t", "check": "true"}, RUN
        )
    assert seen == [["lint first"]]


def test_a_key_in_the_task_does_not_reach_the_worker(world):
    seen = []
    with open_checkpoints(world.database) as saver:
        world.brain(lambda o: seen.append(o) or "ok", saver).invoke(
            {"task": f"use API_KEY={FAKE}", "check": "true"}, RUN
        )
    assert FAKE not in repr(seen)


def test_work_survives_losing_the_sandbox_and_the_process(world, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "a.txt").write_text("old\n")
    space = Workspace.from_folder(root, inside=str(world.inside))
    calls = []

    def worker(order):
        calls.append(1)
        (world.inside / "a.txt").write_text("new\n")
        world.inner.execute = lambda *a, **k: (_ for _ in ()).throw(ConnectionError("lost"))
        return "done"

    saved = Workspace.save_changes
    order = {"task": "t", "check": f"grep -q new {world.inside}/a.txt"}
    with open_checkpoints(world.database) as saver:
        brain = world.brain(worker, saver, workspace=space)
        space.save_changes = lambda box: {"a.txt": "bmV3Cg=="}  # "new\n", saved before the loss
        with pytest.raises(ConnectionError):
            brain.invoke(order, RUN)
    del space.save_changes
    assert Workspace.save_changes is saved

    (world.inside / "a.txt").unlink()  # a new, empty sandbox

    class SecondSandbox(FolderSandbox):
        id = "second"

    world.box = GuardedSandbox(SecondSandbox(world.inside))
    with open_checkpoints(world.database) as saver:
        out = world.brain(worker, saver, workspace=space).invoke(None, RUN)
    assert out["status"] == "passed"
    assert calls == [1]
    assert (root / "a.txt").read_text() == "old\n"


def test_spent_budget_ends_the_run_after_one_last_check(world):
    calls = []

    def worker(order):
        calls.append(order)
        raise BudgetSpentError("token limit reached")

    with open_checkpoints(world.database) as saver:
        out = world.brain(worker, saver, max_attempts=5).invoke(
            {"task": "t", "check": "false"}, RUN
        )
    assert len(calls) == 1
    assert out["status"] == "failed"
    assert out["stopped"] == "token limit reached"


def test_work_finished_before_the_budget_ran_out_still_counts(world):
    def worker(order):
        (world.inside / "ok.txt").touch()
        raise BudgetSpentError("time limit reached")

    with open_checkpoints(world.database) as saver:
        out = world.brain(worker, saver).invoke({"task": "t", "check": "test -f ok.txt"}, RUN)
    assert out["status"] == "passed"


def test_an_agent_going_in_circles_loses_the_attempt_not_the_run(world):
    def worker(order):
        if order.attempt == 1:
            raise GraphRecursionError("60 steps")
        assert "ran out of steps" in order.feedback
        (world.inside / "ok.txt").touch()
        return "done"

    with open_checkpoints(world.database) as saver:
        out = world.brain(worker, saver).invoke({"task": "t", "check": "test -f ok.txt"}, RUN)
    assert (out["status"], out["attempts"]) == ("passed", 2)


def test_checks_and_commands_are_in_the_run_log(world, tmp_path):
    log = RunLog(tmp_path / "r.jsonl")
    world.box.log = log
    with open_checkpoints(world.database) as saver:
        brain = world.brain(lambda o: world.box.execute("git push").output, saver, log=log)
        brain.invoke({"task": "t", "check": "true"}, RUN)
    total = summarise(log.path)
    assert total["checks"] == [True]
    assert total["refused"] == 1


def reviewed(world, saver, worker, *answers, **kw):
    seen = []

    def review(done):
        seen.append(done)
        return answers[len(seen) - 1]

    space = Workspace({"a.py": b"old\n"}, str(world.inside))
    brain = world.brain(worker, saver, workspace=space, review=review, **kw)
    return brain.invoke({"task": "make it new", "check": "true"}, RUN), seen


def test_a_doubt_sends_the_work_back_once_with_the_reason(world):
    orders = []

    def worker(order):
        orders.append(order)
        (world.inside / "a.py").write_text(f"try {len(orders)}\n")
        return "done"

    with open_checkpoints(world.database) as saver:
        out, seen = reviewed(world, saver, worker, "f(0) returns 1, should return 0", "")
    assert (out["status"], out["attempts"], out["doubts"]) == ("passed", 2, "")
    assert "f(0) returns 1" in orders[1].feedback
    assert seen[0].files == {"a.py": "try 1\n"} and "+try 1" in seen[0].patch


def test_the_reviewer_is_given_the_lessons(world):
    from ecc_brain.lessons import Case

    key = world.book.propose("lint first", source="r")
    world.book.evaluate(key, [Case("c", lambda ls: "lint first" in ls)], trials=1)
    world.book.promote(key, approved_by="sam")
    with open_checkpoints(world.database) as saver:
        _, seen = reviewed(world, saver, lambda order: "done", "")
    assert seen[0].lessons == ["lint first"]


def test_a_doubt_that_remains_is_reported_not_hidden(world):
    with open_checkpoints(world.database) as saver:
        out, _ = reviewed(world, saver, lambda o: "done", "still wrong", max_attempts=1)
    assert (out["status"], out["doubts"]) == ("passed", "still wrong")


def test_the_reviewer_is_not_asked_about_work_that_fails_its_check(world):
    with open_checkpoints(world.database) as saver:
        brain = world.brain(
            lambda o: "done", saver, workspace=Workspace({}, str(world.inside)),
            review=lambda done: pytest.fail("asked"),
        )  # fmt: skip
        assert brain.invoke({"task": "t", "check": "false"}, RUN)["status"] == "failed"


def test_no_budget_left_for_a_review_is_a_doubt(world):
    def broke(done):
        raise BudgetSpentError("token limit reached")

    with open_checkpoints(world.database) as saver:
        brain = world.brain(
            lambda o: "done", saver, workspace=Workspace({}, str(world.inside)), review=broke
        )
        out = brain.invoke({"task": "t", "check": "true"}, RUN)
    assert (out["status"], out["attempts"]) == ("passed", 1)
    assert "not reviewed" in out["doubts"]


def test_shared_notes_reach_the_worker(world):
    orders = []
    with open_checkpoints(world.database) as saver:
        world.brain(
            lambda o: orders.append(o) or "ok", saver, notes=lambda task: [f"about {task}"]
        ).invoke({"task": "t", "check": "true"}, RUN)
    assert orders[0].notes == ["about t"]


def test_the_lesson_is_written_from_what_went_wrong_even_after_a_pass(world):
    states = []

    def worker(order):
        if order.feedback:
            (world.inside / "ok.txt").touch()
        return "tried"

    with open_checkpoints(world.database) as saver:
        world.brain(worker, saver, reflect=lambda s: states.append(s) or "x").invoke(
            {"task": "t", "check": "test -f ok.txt || (echo no ok.txt; exit 1)"}, RUN
        )
    assert (states[0]["status"], "no ok.txt" in states[0]["setback"]) == ("passed", True)


@pytest.mark.parametrize("slip", [ModelFailedError("bad reply"), GraphRecursionError("60")])
def test_an_unfinished_attempt_is_tried_again_even_if_the_check_passes(world, slip):
    seen = []

    def worker(order):
        seen.append(order.feedback)
        if len(seen) == 1:
            raise slip
        return "done"

    with open_checkpoints(world.database) as saver:
        out = world.brain(worker, saver).invoke({"task": "t", "check": "true"}, RUN)
    assert "before it finished" in seen[1]
    assert (out["status"], out["attempts"], out["doubts"]) == ("passed", 2, "")


def test_an_attempt_that_never_finished_is_not_called_done(world):
    def worker(order):
        raise ModelFailedError("bad reply")

    with open_checkpoints(world.database) as saver:
        out = world.brain(worker, saver).invoke({"task": "t", "check": "true"}, RUN)
    assert "before it finished" in out["doubts"]


def test_no_money_left_for_a_lesson_does_not_lose_the_work(world):
    def reflect(_state):
        raise BudgetSpentError("spending limit")

    with open_checkpoints(world.database) as saver:
        out = world.brain(lambda o: "tried", saver, reflect=reflect).invoke(
            {"task": "t", "check": "false"}, RUN
        )
    assert (out["status"], out["attempts"]) == ("failed", 2)
