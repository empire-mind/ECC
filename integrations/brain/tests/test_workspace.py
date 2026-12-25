import subprocess

import pytest

from ecc_brain.workspace import KeyInChangesError, Workspace
from fakes import FolderSandbox


def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_text("ignored.txt\n")
    (root / "ignored.txt").write_text("x")
    (root / "a.py").write_text("one\ntwo\n")
    (root / "no_newline.txt").write_text("end")
    (root / "gone.txt").write_text("bye\n")
    (root / ".env").write_text("API_KEY=1")
    (root / "server.pem").write_text("k")
    return root


def test_only_project_files_go_in_and_key_files_stay_out(tmp_path):
    space = Workspace.from_folder(project(tmp_path))
    assert set(space.files) == {".gitignore", "a.py", "no_newline.txt", "gone.txt"}
    assert set(space.withheld) == {".env", "server.pem"}


def test_changes_come_back_as_a_patch_git_can_apply(tmp_path):
    root = project(tmp_path)
    inside = tmp_path / "inside"
    inside.mkdir()
    box = FolderSandbox(inside)
    space = Workspace.from_folder(root, inside=str(inside))
    space.send(box)
    (inside / "a.py").write_text("one\nTWO\n")
    (inside / "no_newline.txt").write_text("END")
    (inside / "new dir").mkdir()
    (inside / "new dir" / "b.py").write_text("new\n")
    (inside / "gone.txt").unlink()

    patch = space.collect_patch(box)

    assert (root / "a.py").read_text() == "one\ntwo\n"
    subprocess.run(["git", "apply", "-"], cwd=root, input=patch, text=True, check=True)
    assert (root / "a.py").read_text() == "one\nTWO\n"
    assert (root / "no_newline.txt").read_text() == "END"
    assert (root / "new dir" / "b.py").read_text() == "new\n"
    assert not (root / "gone.txt").exists()


def test_no_changes_gives_an_empty_patch(tmp_path):
    inside = tmp_path / "inside"
    inside.mkdir()
    box = FolderSandbox(inside)
    space = Workspace.from_folder(project(tmp_path), inside=str(inside))
    space.send(box)
    assert space.collect_patch(box) == ""


def test_file_holding_a_key_stays_out(tmp_path):
    root = project(tmp_path)
    (root / "config.py").write_text("KEY = 'ghp_" + "a1B2" * 9 + "'\n")
    assert "config.py" in Workspace.from_folder(root).withheld


def test_changes_survive_the_loss_of_the_sandbox(tmp_path):
    root = project(tmp_path)
    first, second = tmp_path / "first", tmp_path / "second"
    for folder in (first, second):
        folder.mkdir()
    space = Workspace.from_folder(root, inside=str(first))
    space.send(FolderSandbox(first))
    (first / "a.py").write_text("token = get_token()\n")
    (first / "gone.txt").unlink()
    saved = space.save_changes(FolderSandbox(first))

    space.inside = str(second)
    space.restore(FolderSandbox(second), saved)
    assert (second / "a.py").read_text() == "token = get_token()\n"
    assert not (second / "gone.txt").exists()
    assert (second / "no_newline.txt").read_text() == "end"


def test_a_key_written_by_the_agent_does_not_leave(tmp_path):
    inside = tmp_path / "inside"
    inside.mkdir()
    box = FolderSandbox(inside)
    space = Workspace.from_folder(project(tmp_path), inside=str(inside))
    space.send(box)
    (inside / "a.py").write_text("KEY = 'ghp_" + "a1B2" * 9 + "'\n")
    with pytest.raises(KeyInChangesError):
        space.collect_patch(box)


def test_git_is_not_given_the_model_key(tmp_path, monkeypatch):
    monkeypatch.setenv("BRAIN_GATEWAY_KEY", "do-not-share-me")
    given = {}

    def run(*_, env=None, **__):
        given.update(env or {"BRAIN_GATEWAY_KEY": "inherited"})
        return subprocess.CompletedProcess([], 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    Workspace.from_folder(tmp_path)
    assert given["PATH"] and "BRAIN_GATEWAY_KEY" not in given
