from text import initials


def test_initials():
    assert initials('Ada May Lovelace') == 'AML'
    assert initials('') == ''
