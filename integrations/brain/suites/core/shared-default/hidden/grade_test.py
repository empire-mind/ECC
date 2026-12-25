from settings import DEFAULTS, load


def test_nested_override_keeps_the_other_nested_values():
    assert load({"alerts": {"sms": True}})["alerts"] == {"email": True, "sms": True}


def test_changing_a_result_does_not_change_the_defaults():
    load()["alerts"]["email"] = False
    assert load()["alerts"]["email"] is True


def test_overrides_are_not_modified():
    mine = {"alerts": {"sms": True}}
    load(mine)
    assert mine == {"alerts": {"sms": True}}
    assert DEFAULTS == {"theme": "light", "alerts": {"email": True, "sms": False}}
