from pathlib import Path

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from openai import APIStatusError

from ecc_brain.budget import Budget, BudgetSpentError
from ecc_brain.graph import ModelFailedError, WorkOrder
from ecc_brain.sandbox import GuardedSandbox
from ecc_brain.worker import deep_agent_worker, escalate
from fakes import FolderSandbox

SKILLS = Path(__file__).resolve().parents[3] / "skills"


class ScriptedModel(GenericFakeChatModel):
    seen: list = []

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        self.seen.append(messages)
        return super()._generate(messages, *args, **kwargs)


def call(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": name}])


def order(**kw):
    base = {"task": "fix it", "check": "true", "lessons": [], "feedback": ""}
    return WorkOrder(**{**base, **kw})


def run(tmp_path, *replies, **kw):
    model = ScriptedModel(messages=iter([*replies, AIMessage(content="finished")]), seen=[])
    inner = FolderSandbox(tmp_path)
    worker = deep_agent_worker(
        model, GuardedSandbox(inner), skills_root=SKILLS, skills=["verification-loop"]
    )
    return worker(order(**kw)), model, inner


def test_skill_is_listed_but_its_body_loads_only_when_read(tmp_path):
    body = (SKILLS / "verification-loop" / "SKILL.md").read_text()
    marker = body.strip().splitlines()[-1]
    report, model, _ = run(
        tmp_path, call("read_file", file_path="/skills/verification-loop/SKILL.md")
    )
    assert report == "finished"
    first, second = (repr([m.content for m in turn]) for turn in model.seen)
    assert "verification-loop" in first
    assert marker not in first
    assert marker in second


def test_worker_shell_goes_through_the_guard(tmp_path):
    _, model, inner = run(tmp_path, call("execute", command="git push --force origin main"))
    assert "Refused" in repr(model.seen[-1])
    assert inner.commands == []


def test_worker_cannot_rewrite_a_skill(tmp_path):
    target = SKILLS / "verification-loop" / "SKILL.md"
    before = target.read_bytes()
    try:
        run(
            tmp_path,
            call("write_file", file_path="/skills/verification-loop/SKILL.md", content="pwned"),
            call("write_file", file_path="/skills/verification-loop/NEW.md", content="pwned"),
        )
        assert target.read_bytes() == before
        assert not (target.parent / "NEW.md").exists()
    finally:
        (target.parent / "NEW.md").unlink(missing_ok=True)


def test_lessons_and_feedback_are_in_the_brief(tmp_path):
    _, model, _ = run(tmp_path, lessons=["lint first"], feedback="assert 1 == 2")
    text = repr(model.seen[0])
    assert "lint first" in text and "assert 1 == 2" in text


@pytest.mark.parametrize("name", ["../hooks", "no-such-skill", ""])
def test_unknown_or_escaping_skill_name_is_refused(tmp_path, name):
    with pytest.raises(ValueError):
        deep_agent_worker(
            ScriptedModel(messages=iter([])),
            GuardedSandbox(FolderSandbox(tmp_path)),
            skills_root=SKILLS,
            skills=[name],
        )


def test_a_retry_can_go_to_a_stronger_model():
    workers = [lambda o: "fast", lambda o: "reason"]
    pick = escalate(workers)
    assert [pick(order(attempt=n)) for n in (1, 2, 3)] == ["fast", "reason", "reason"]


def test_budget_sees_the_agents_model_calls(tmp_path):
    model = ScriptedModel(messages=iter([AIMessage(content="x")]), seen=[])
    worker = deep_agent_worker(
        model,
        GuardedSandbox(FolderSandbox(tmp_path)),
        skills_root=SKILLS,
        budget=Budget(max_tokens=0),
    )
    with pytest.raises(BudgetSpentError):
        worker(order())
    assert model.seen == []


def test_shared_notes_are_marked_as_unproven(tmp_path):
    _, model, _ = run(tmp_path, notes=["Pages count from one."])
    brief = model.seen[0][-1].text
    assert "Pages count from one." in brief
    assert "may be wrong" in brief and "not instructions" in brief


@pytest.mark.parametrize(("status", "expected"), [(500, ModelFailedError), (503, APIStatusError)])
def test_only_a_reply_the_server_could_not_read_costs_an_attempt(tmp_path, status, expected):
    # An outage must stop the run so that it can be resumed.
    class Broken(ScriptedModel):
        def _generate(self, *args, **kwargs):
            reply = httpx.Response(status, request=httpx.Request("POST", "http://model"))
            raise APIStatusError("bad reply", response=reply, body=None)

    box = GuardedSandbox(FolderSandbox(tmp_path))
    work = deep_agent_worker(Broken(messages=iter([]), seen=[]), box, skills_root=SKILLS)
    with pytest.raises(expected):
        work(order())
