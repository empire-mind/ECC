import json
import subprocess
from pathlib import Path

import pytest

from ecc_brain.vault import VaultUnavailableError, recall_notes

ECC = Path(__file__).resolve().parents[3]


@pytest.fixture
def project(tmp_path, monkeypatch):
    for name in ("ECC_MEMORY_PROJECT_ROOT", "ECC_MEMORY_USER_ROOT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    root = tmp_path / "project"
    (root / ".git").mkdir(parents=True)
    return root


def save(project, title, body, *extra):
    done = subprocess.run(
        ["node", str(ECC / "scripts/memory.js"), "save", "--title", title, "--stdin", "--json"]
        + [*extra],
        cwd=project, input=body, capture_output=True, text=True, check=True,
    )  # fmt: skip
    return json.loads(done.stdout)["memory"]["id"]


def test_a_correction_comes_first_and_the_old_note_is_marked(project):
    old = save(project, "Page numbers", "Pages count from zero.")
    save(project, "Page numbers changed", "Pages count from one.", "--corrects", old)
    notes = recall_notes("fix the page numbers", project, ECC)
    assert "count from one" in notes[0]
    assert notes[1].startswith("OUT OF DATE") and old in notes[1]


def test_personal_notes_and_other_projects_stay_out(project, tmp_path):
    save(project, "Page numbers", "Personal.", "--scope", "user")
    other = tmp_path / "other"
    (other / ".git").mkdir(parents=True)
    save(other, "Page numbers", "Another project.")
    assert recall_notes("page numbers", project, ECC) == []


def test_a_task_that_starts_with_a_dash_is_not_an_option(project):
    assert recall_notes("--scope user", project, ECC) == []


def test_a_missing_vault_command_is_reported(project, tmp_path):
    with pytest.raises(VaultUnavailableError):
        recall_notes("page numbers", project, tmp_path)


def test_the_model_key_is_not_passed_to_the_vault_program(project, monkeypatch):
    monkeypatch.setenv("BRAIN_GATEWAY_KEY", "do-not-share-me")
    given = {}

    def run(*_, env=None, **__):
        given.update(env or {"BRAIN_GATEWAY_KEY": "inherited"})
        return subprocess.CompletedProcess([], 0, '{"results": []}', "")

    monkeypatch.setattr(subprocess, "run", run)
    recall_notes("t", project, ECC)
    assert given["HOME"] and "BRAIN_GATEWAY_KEY" not in given
