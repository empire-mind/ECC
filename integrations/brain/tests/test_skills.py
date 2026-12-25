from pathlib import Path

import pytest

from ecc_brain.skills import pick_skills

SKILLS = Path(__file__).resolve().parents[3] / "skills"


# What a person would open for each task. The real library is searched, not a sample.
@pytest.mark.parametrize(
    "task, wanted",
    [
        ("Fix the failing pytest fixtures in our Python tests", "python-testing"),
        ("Tidy this Python module so it follows PEP 8 and has type hints", "python-patterns"),
        ("The Postgres query on orders is slow, add the right index", "postgres-patterns"),
        ("Write a Dockerfile and compose file for the API", "docker-patterns"),
        ("Our React component re-renders too often", "react-performance"),
        ("Add table driven tests to this Go package", "golang-testing"),
        ("Check the login endpoint for security holes in user input", "security-review"),
        ("Add a column to the users table with a safe database migration", "database-migrations"),
        ("Design REST API endpoints with pagination and status codes", "api-design"),
        ("Write Playwright end to end tests for checkout", "e2e-testing"),
        ("Fix the borrow checker error in this Rust crate", "rust-patterns"),
        ("Our Kubernetes deployment has no health probes", "kubernetes-patterns"),
    ],
)
def test_the_right_skill_is_offered(task, wanted):
    assert wanted in pick_skills(task, SKILLS)


def test_never_offers_more_than_the_limit():
    assert len(pick_skills("python api tests database security docker", SKILLS, limit=3)) == 3


def test_offers_nothing_when_nothing_fits():
    assert pick_skills("zzqx", SKILLS) == []


def test_ignores_broken_or_unsafe_folders(tmp_path):
    for name in ("good-one", "Bad_Name", "empty"):
        (tmp_path / name).mkdir()
    text = "---\nname: x\ndescription: zebra stripes\n---\n"
    (tmp_path / "good-one" / "SKILL.md").write_text(text)
    (tmp_path / "Bad_Name" / "SKILL.md").write_text(text)
    assert pick_skills("zebra", tmp_path) == ["good-one"]
