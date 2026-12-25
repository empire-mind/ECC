def merge(bookings):
    """Join bookings that overlap or touch.

    `bookings` is a list of (start, end) tuples in any order. Return a new sorted list of tuples.
    Raise ValueError if a booking ends before it starts. Do not change the list passed in.
    """
    joined = []
    for start, end in sorted(bookings):
        if end < start:
            raise ValueError(f"booking ends before it starts: {(start, end)}")
        if joined and start <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(end, joined[-1][1]))
        else:
            joined.append((start, end))
    return joined
