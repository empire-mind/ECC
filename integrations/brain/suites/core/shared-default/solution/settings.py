from copy import deepcopy

DEFAULTS = {"theme": "light", "alerts": {"email": True, "sms": False}}


def _merge(base, extra):
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = deepcopy(value)
    return base


def load(overrides=None):
    """Return the defaults with the user's overrides applied, including nested ones."""
    return _merge(deepcopy(DEFAULTS), overrides or {})
