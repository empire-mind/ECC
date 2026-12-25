import pytest
from intervals import merge


def test_unsorted_touching_and_nested():
    assert merge([(8, 9), (1, 10), (10, 12), (20, 21)]) == [(1, 12), (20, 21)]


def test_empty():
    assert merge([]) == []


def test_backwards_booking():
    with pytest.raises(ValueError):
        merge([(1, 2), (5, 4)])


def test_input_is_untouched():
    mine = [(3, 4), (1, 2)]
    merge(mine)
    assert mine == [(3, 4), (1, 2)]
