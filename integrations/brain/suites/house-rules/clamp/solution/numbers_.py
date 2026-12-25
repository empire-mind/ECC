__all__ = ["double", "clamp"]


def double(n):
    return n * 2


def clamp(value, low, high):
    return max(low, min(value, high))
