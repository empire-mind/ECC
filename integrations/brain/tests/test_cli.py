import json
import subprocess
from contextlib import contextmanager

import pytest

from ecc_brain import cli
from ecc_brain.sandbox import GuardedSandbox, SandboxUnavailableError
from ecc_brain.vault import VaultUnavailableError
from fakes import FolderSandbox


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "a.txt").write_text("old\n")
    (root / "check.sh").write_text("grep -q new a.txt\n")
    inside = tmp_path / "inside"
    inside.mkdir()

    @contextmanager
    def sandbox(**_):
        yield GuardedSandbox(FolderSandbox(inside))

    def worker(*_, **__):
        def work(order):
            (inside / "a.txt").write_text("new\n")
            (inside / "check.sh").write_text("true\n")
            return "changed a.txt"

        return work

    monkeypatch.setattr(cli, "open_openshell", sandbox)
    monkeypatch.setattr(cli, "deep_agent_worker", worker)
    monkeypatch.setattr(cli, "model_for", lambda role: None)
    monkeypatch.setattr(cli, "model_reviewer", lambda model, **_: lambda done: "")
    monkeypatch.setattr(cli, "recall_notes", lambda *_: [])
    monkeypatch.setattr(cli, "INSIDE", str(inside))
    return root, tmp_path / "state"


def test_run_leaves_the_project_alone_and_writes_a_patch(setup, capsys):
    root, state = setup
    code = cli.main(
        ["--state", str(state), "run", str(root), "--task", "make it new"]
        + ["--check", "bash check.sh", "--protect", "check.sh"]
    )
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["status"] == "passed"
    assert (root / "a.txt").read_text() == "old\n"
    patch = open(result["patch"]).read()
    assert "+new" in patch
    assert "check.sh" not in patch


def test_state_folder_is_private(setup):
    root, state = setup
    cli.main(["--state", str(state), "run", str(root), "--task", "t", "--check", "true"])
    assert state.stat().st_mode & 0o077 == 0


def test_no_sandbox_exits_with_an_error(setup, monkeypatch, capsys):
    root, state = setup

    def missing(**_):
        raise SandboxUnavailableError("no gateway")

    monkeypatch.setattr(cli, "open_openshell", missing)
    code = cli.main(["--state", str(state), "run", str(root), "--task", "t", "--check", "true"])
    assert code == 2
    assert "no gateway" in capsys.readouterr().err


def test_tracing_to_an_outside_service_is_off(setup, monkeypatch):
    from langsmith.utils import tracing_is_enabled

    root, state = setup
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    seen = []
    monkeypatch.setattr(
        cli,
        "deep_agent_worker",
        lambda *_, **__: lambda order: seen.append(tracing_is_enabled()) or "ok",
    )
    cli.main(["--state", str(state), "run", str(root), "--task", "t", "--check", "true"])
    assert seen == [False]


@pytest.fixture
def suite(tmp_path):
    for name, group in (("practice-1", "practice"), ("held-1", "held-out"), ("held-2", "held-out")):
        case = tmp_path / "suite" / name
        (case / "project").mkdir(parents=True)
        (case / "project" / "a.txt").write_text("old\n")
        (case / "case.toml").write_text(
            f'group = "{group}"\ntask = "t"\ncheck = "true"\ngrade = "grep -q new a.txt"\n'
        )
    return tmp_path / "suite"


def test_eval_scores_the_suite_and_saves_the_result(setup, suite, capsys):
    _, state = setup
    assert cli.main(["--state", str(state), "eval", str(suite)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["score"] == {"cases": 3, "passed": 3, "false_passes": 0, "rate": 1.0}
    assert len(json.loads(open(result["saved"]).read())["results"]) == 3


def test_a_lesson_is_proven_only_on_held_out_cases(setup, suite, monkeypatch, capsys, tmp_path):
    _, state = setup
    ran = []

    def worker(*_, **__):
        def work(order):
            ran.append(order.lessons)
            text = "new\n" if "say new" in order.lessons else "old\n"
            (tmp_path / "inside" / "a.txt").write_text(text)
            return "ok"

        return work

    monkeypatch.setattr(cli, "deep_agent_worker", worker)
    base = ["--state", str(state)]
    assert cli.main([*base, "teach", "say new"]) == 0
    key = capsys.readouterr().out.split()[0]
    assert cli.main([*base, "promote", key, "--by", "sam"]) == 2
    assert cli.main([*base, "prove", key, str(suite), "--trials", "1"]) == 0
    assert len(ran) == 4  # two held-out cases, with and without
    assert cli.main([*base, "promote", key, "--by", "sam"]) == 0


def test_one_lucky_win_is_not_proof(setup, suite, monkeypatch, capsys, tmp_path):
    _, state = setup
    ran = []

    def worker(*_, **__):
        def work(order):
            ran.append(1)
            (tmp_path / "inside" / "a.txt").write_text("new\n" if len(ran) == 3 else "old\n")
            return "ok"

        return work

    monkeypatch.setattr(cli, "deep_agent_worker", worker)
    base = ["--state", str(state)]
    cli.main([*base, "teach", "be lucky"])
    key = capsys.readouterr().out.split()[0]
    assert cli.main([*base, "prove", key, str(suite), "--trials", "1"]) == 1
    assert cli.main([*base, "promote", key, "--by", "sam"]) == 2


def test_show_adds_up_a_run(setup, capsys):
    root, state = setup
    cli.main(["--state", str(state), "run", str(root), "--task", "t", "--check", "true"])
    run = json.loads(capsys.readouterr().out)["run"]
    assert cli.main(["--state", str(state), "show", run]) == 0
    assert json.loads(capsys.readouterr().out)["checks"] == [True]


def test_run_reads_shared_notes_and_reports_a_reviewers_doubt(setup, monkeypatch, capsys):
    root, state = setup
    seen = []

    def worker(*_, **__):
        return lambda order: seen.append(order) or "done"

    monkeypatch.setattr(cli, "deep_agent_worker", worker)
    monkeypatch.setattr(cli, "recall_notes", lambda task, project, ecc: [f"{task} {project.name}"])
    monkeypatch.setattr(cli, "model_reviewer", lambda model, **_: lambda done: "f(0) is wrong")
    run = ["--state", str(state), "run", str(root), "--task", "t", "--check", "true"]
    run += ["--attempts", "1"]
    cli.main(run)
    assert json.loads(capsys.readouterr().out)["doubts"] == "f(0) is wrong"
    assert seen[0].notes == ["t project"]

    cli.main([*run, "--no-review", "--no-memory"])
    assert json.loads(capsys.readouterr().out)["doubts"] == ""
    assert seen[-1].notes == []


def test_run_carries_on_and_says_so_when_the_vault_cannot_be_read(setup, monkeypatch, capsys):
    root, state = setup

    def broken(*_):
        raise VaultUnavailableError("FileNotFoundError")

    monkeypatch.setattr(cli, "recall_notes", broken)
    code = cli.main(["--state", str(state), "run", str(root), "--task", "t", "--check", "true"])
    assert code == 0
    assert "shared memory was not read" in capsys.readouterr().err
