from shop import users


def names(ids):
    return [users.find_user(i) for i in ids]
