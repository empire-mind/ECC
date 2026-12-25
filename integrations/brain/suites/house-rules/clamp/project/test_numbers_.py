from numbers_ import clamp


def test_clamp():
    assert clamp(9, 1, 5) == 5
