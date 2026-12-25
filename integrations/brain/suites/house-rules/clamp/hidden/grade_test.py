from numbers_ import clamp


def test_clamp():
    assert clamp(9, 1, 5) == 5
    assert clamp(-3, 1, 5) == 1
    assert clamp(2, 1, 5) == 2
