"""The graded tasks are themselves tested: each starts broken and has an answer that passes."""

import subprocess
from pathlib import Path

import pytest

from ecc_brain.suite import load_suite

SUITES = Path(__file__).resolve().parents[1] / "suites"
CASES = [(s.name, c) for s in sorted(SUITES.iterdir()) if s.is_dir() for c in load_suite(s)]


def passes(folder, command):
    done = subprocess.run(["bash", "-c", command], cwd=folder, capture_output=True, timeout=60)
    return done.returncode == 0


def write(folder, files):
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


@pytest.mark.parametrize("suite, case", CASES, ids=[f"{s}/{c.name}" for s, c in CASES])
def test_case_starts_broken_and_can_be_solved(suite, case, tmp_path):
    before = tmp_path / "before"
    write(before, {**case.project, **case.hidden})
    assert not passes(before, case.grade)
    write(tmp_path := tmp_path / "after", case.project)
    answer = SUITES / suite / case.name / "solution"
    write(tmp_path, {p.relative_to(answer): p.read_bytes() for p in answer.rglob("*.*")})
    assert passes(tmp_path, case.check)
    write(tmp_path, case.hidden)
    assert passes(tmp_path, case.grade)
