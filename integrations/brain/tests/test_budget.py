import pytest
from langchain_core.messages import AIMessage

from ecc_brain.budget import Budget, BudgetSpentError
from ecc_brain.runlog import RunLog, summarise
from test_worker import ScriptedModel


def reply(tokens_in, tokens_out):
    usage = {"input_tokens": tokens_in, "output_tokens": tokens_out}
    return AIMessage(content="ok", usage_metadata={**usage, "total_tokens": tokens_in + tokens_out})


def model(*replies):
    return ScriptedModel(messages=iter(replies), seen=[])


def test_counts_tokens_from_every_call():
    budget = Budget(max_tokens=1000)
    config = {"callbacks": [budget]}
    m = model(reply(10, 5), reply(20, 5))
    m.invoke("a", config)
    m.invoke("b", config)
    assert budget.tokens == 40


def test_stops_before_the_next_call_once_tokens_are_spent():
    budget = Budget(max_tokens=10)
    m = model(reply(10, 5), reply(1, 1))
    m.invoke("a", {"callbacks": [budget]})
    with pytest.raises(BudgetSpentError, match="token"):
        m.invoke("b", {"callbacks": [budget]})
    assert len(m.seen) == 1


def test_stops_when_time_is_up():
    now = [0.0]
    budget = Budget(max_seconds=60, clock=lambda: now[0])
    m = model(reply(1, 1), reply(1, 1))
    m.invoke("a", {"callbacks": [budget]})
    now[0] = 61
    with pytest.raises(BudgetSpentError, match="time"):
        m.invoke("b", {"callbacks": [budget]})


def test_writes_each_call_to_the_run_log(tmp_path):
    path = tmp_path / "r.jsonl"
    m = model(reply(10, 5))
    m.invoke("a", {"callbacks": [Budget(log=RunLog(path))]})
    assert summarise(path)["tokens_in"] == 10
