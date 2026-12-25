from days import is_weekend


def test_is_weekend():
    assert is_weekend(__import__('datetime').date(2026, 1, 3)) == True
