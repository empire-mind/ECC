from shop.orders import label
from shop.users import find_user


def test_find_user():
    assert find_user(1) == "Ada"


def test_label():
    assert label({"user": 2, "item": "tea"}) == "Lin: tea"
