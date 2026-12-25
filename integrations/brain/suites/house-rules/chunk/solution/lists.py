__all__ = ["first", "chunk"]


def first(items):
    return items[0]


def chunk(items, size):
    return [items[i : i + size] for i in range(0, len(items), size)]
