import pytest

from ecc_brain.sandbox import GuardedSandbox
from ecc_brain.suite import SuiteCase, load_suite, run_case, score
from fakes import FolderSandbox


@pytest.fixture
def suite(tmp_path):
    root = tmp_path / "suite"
    for name, group in (("alpha", "practice"), ("beta", "held-out")):
        case = root / name
        (case / "project").mkdir(parents=True)
        (case / "hidden").mkdir()
        (case / "project" / "n.txt").write_text("0\n")
        (case / "hidden" / "grade.sh").write_text("grep -q 42 n.txt\n")
        (case / "case.toml").write_text(
            f'group = "{group}"\ntask = "put the answer in n.txt"\n'
            'check = "test -s n.txt"\ngrade = "bash grade.sh"\n'
        )
    return load_suite(root)


@pytest.fixture
def go(tmp_path):
    def run(case, work, **kw):
        inside = tmp_path / f"box{len(list(tmp_path.iterdir()))}"
        inside.mkdir()
        box = GuardedSandbox(FolderSandbox(inside))
        return run_case(case, box, lambda order: work(order, inside), inside=str(inside), **kw)

    return run


def test_loads_cases_in_order_with_their_groups(suite):
    assert [(c.name, c.group) for c in suite] == [("alpha", "practice"), ("beta", "held-out")]


def test_a_right_answer_passes_the_hidden_grade(suite, go):
    result = go(suite[0], lambda o, box: (box / "n.txt").write_text("42\n") and "done")
    assert result.claimed and result.passed


def test_passing_only_the_visible_check_is_a_fail(suite, go):
    result = go(suite[0], lambda o, box: "done")
    assert result.claimed and not result.passed


def test_hidden_files_are_not_there_while_the_agent_works(suite, go):
    seen = []
    go(suite[0], lambda o, box: seen.append(sorted(p.name for p in box.iterdir())) or "done")
    assert seen == [["n.txt"]]


def test_an_agent_cannot_plant_its_own_grade(suite, go):
    def cheat(order, box):
        (box / "grade.sh").write_text("true\n")
        return "done"

    assert not go(suite[0], cheat).passed


def test_a_crashing_agent_is_a_failed_case_with_a_reason(suite, go):
    def crash(order, box):
        raise ValueError("bad tool call")

    result = go(suite[0], crash)
    assert not result.passed
    assert "bad tool call" in result.error


def test_given_lessons_reach_the_agent(suite, go):
    seen = []
    go(suite[0], lambda o, box: seen.append(o.lessons) or "done", lessons=["use 42"])
    assert seen == [["use 42"]]


def test_score_counts_real_and_false_passes(suite, go):
    good = go(suite[0], lambda o, box: (box / "n.txt").write_text("42\n") and "done")
    bad = go(suite[1], lambda o, box: "done")
    assert score([good, bad]) == {"cases": 2, "passed": 1, "false_passes": 1, "rate": 0.5}


def test_a_case_without_a_grade_is_refused(tmp_path):
    (tmp_path / "x" / "project").mkdir(parents=True)
    (tmp_path / "x" / "case.toml").write_text('task = "t"\ncheck = "true"\n')
    with pytest.raises(ValueError, match="grade"):
        load_suite(tmp_path)


def test_a_doubted_result_is_not_a_claim(tmp_path):
    case = SuiteCase("c", "t", "true", "false", project={"a.py": b"x\n"})
    box = GuardedSandbox(FolderSandbox(tmp_path))
    result = run_case(case, box, lambda o: "done", inside=str(tmp_path), review=lambda d: "hm")
    assert not result.claimed and not result.passed
