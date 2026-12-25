import warnings

_USERS = {1: "Ada", 2: "Lin"}


def find_user(user_id):
    return _USERS.get(user_id)


def get_usr(user_id):
    warnings.warn("use find_user", DeprecationWarning, stacklevel=2)
    return find_user(user_id)
