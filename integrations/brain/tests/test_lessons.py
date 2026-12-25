import pytest
from langgraph.store.memory import InMemoryStore

from ecc_brain.lessons import Case, LessonBook, NotProvenError


@pytest.fixture
def book():
    return LessonBook(InMemoryStore())


def helps(lessons):
    return "run the linter first" in lessons


def test_new_lesson_is_quarantined_and_not_recalled(book):
    book.propose("run the linter first", source="run-1")
    assert book.recall("anything") == []


def test_same_lesson_twice_is_one_entry(book):
    assert book.propose("x", source="a") == book.propose("x", source="b")
    assert len(book.all()) == 1


def test_unproven_lesson_cannot_be_promoted(book):
    key = book.propose("run the linter first", source="run-1")
    with pytest.raises(NotProvenError):
        book.promote(key, approved_by="sam")


def test_lesson_that_improves_the_held_out_score_can_be_promoted(book):
    key = book.propose("run the linter first", source="run-1")
    report = book.evaluate(key, [Case("lint", helps), Case("other", lambda _: True)], trials=2)
    assert (report.before, report.after) == (0.5, 1.0)
    assert report.proven
    assert book.recall("anything") == []
    book.promote(key, approved_by="sam")
    assert book.recall("anything") == ["run the linter first"]


def test_better_average_with_one_regression_is_rejected(book):
    key = book.propose("run the linter first", source="run-1")
    cases = [Case("a", helps), Case("b", helps), Case("broke", lambda ls: not helps(ls))]
    report = book.evaluate(key, cases, trials=1)
    assert report.after > report.before
    assert report.regressed == ["broke"]
    with pytest.raises(NotProvenError):
        book.promote(key, approved_by="sam")


def test_no_improvement_is_not_proof(book):
    key = book.propose("be nice", source="run-1")
    assert not book.evaluate(key, [Case("a", lambda _: True)], trials=1).proven


def test_promotion_needs_a_named_person(book):
    key = book.propose("run the linter first", source="run-1")
    book.evaluate(key, [Case("lint", helps)], trials=1)
    with pytest.raises(ValueError):
        book.promote(key, approved_by=" ")


def test_proposing_again_does_not_undo_a_promotion(book):
    key = book.propose("run the linter first", source="run-1")
    book.evaluate(key, [Case("lint", helps)], trials=1)
    book.promote(key, approved_by="sam")
    book.propose("run the linter first", source="run-2")
    assert book.recall("anything") == ["run the linter first"]
