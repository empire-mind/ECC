import json

from ecc_brain.runlog import RunLog, summarise


def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def test_each_event_is_one_line_with_a_time(tmp_path):
    log = RunLog(tmp_path / "r.jsonl")
    log.event("command", command="ls", exit_code=0)
    (entry,) = lines(tmp_path / "r.jsonl")
    assert entry["kind"] == "command" and entry["command"] == "ls" and entry["at"]


def test_keys_never_reach_the_log(tmp_path):
    log = RunLog(tmp_path / "r.jsonl")
    log.event("command", command="export API_KEY=sk-ant-REDACTED")
    assert "abcdefghijklmnopqrstuvwxyz" not in (tmp_path / "r.jsonl").read_text()


def test_log_is_private(tmp_path):
    RunLog(tmp_path / "r.jsonl").event("x")
    assert (tmp_path / "r.jsonl").stat().st_mode & 0o077 == 0


def test_summary_adds_up_the_run(tmp_path):
    path = tmp_path / "r.jsonl"
    log = RunLog(path)
    log.event("model", role="fast", tokens_in=100, tokens_out=20, seconds=1.5)
    log.event("model", role="reason", tokens_in=50, tokens_out=5, seconds=2.0)
    log.event("command", command="ls", exit_code=0, seconds=0.1)
    log.event("command", command="git push", exit_code=126, refused=True)
    log.event("check", passed=True)
    total = summarise(path)
    assert total["model_calls"] == 2
    assert (total["tokens_in"], total["tokens_out"]) == (150, 25)
    assert total["model_seconds"] == 3.5
    assert (total["commands"], total["refused"]) == (2, 1)
    assert total["checks"] == [True]


def test_a_half_written_last_line_does_not_break_the_summary(tmp_path):
    path = tmp_path / "r.jsonl"
    RunLog(path).event("check", passed=False)
    with path.open("a") as f:
        f.write('{"kind": "mod')
    assert summarise(path)["checks"] == [False]
