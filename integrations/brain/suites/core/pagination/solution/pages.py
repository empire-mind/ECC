def page_count(total, size):
    return -(-total // size)


def page(items, number, size):
    """Return page `number`, counting from 1. A page outside the range is an empty list."""
    if number < 1:
        return []
    start = (number - 1) * size
    return items[start : start + size]
