import warnings

import pytest
from shop import users
from shop.orders import label
from shop.report import names


def test_callers_use_the_new_name():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert label({"user": 1, "item": "tea"}) == "Ada: tea"
        assert names([1, 2]) == ["Ada", "Lin"]
        assert users.find_user(2) == "Lin"


def test_old_name_warns():
    with pytest.warns(DeprecationWarning):
        assert users.get_usr(1) == "Ada"
