import json
import subprocess
from contextlib import contextmanager

import pytest

from ecc_brain import cli
from ecc_brain.sandbox import GuardedSandbox, SandboxUnavailableError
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
