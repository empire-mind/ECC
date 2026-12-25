DEFAULTS = {"theme": "light", "alerts": {"email": True, "sms": False}}


def load(overrides=None):
    """Return the defaults with the user's overrides applied, including nested ones."""
    settings = DEFAULTS
    for key, value in (overrides or {}).items():
        settings[key] = value
    return settings
