from shop.users import find_user


def label(order):
    return f"{find_user(order['user'])}: {order['item']}"
