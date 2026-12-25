from settings import load


def test_theme_does_not_leak():
    load({"theme": "dark"})
    assert load()["theme"] == "light"
