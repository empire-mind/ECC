from shop.users import get_usr


def label(order):
    return f"{get_usr(order['user'])}: {order['item']}"
