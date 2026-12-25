__all__ = ["tomorrow", "is_weekend"]


def tomorrow(day):
    return (day + 1) % 7


def is_weekend(date):
    return date.weekday() >= 5
