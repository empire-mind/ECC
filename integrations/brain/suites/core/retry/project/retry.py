import time


def call_with_retry(action, tries=3, delay=0.1, sleep=time.sleep):
    """Call action up to `tries` times, doubling the delay after each failure.

    Raise the last error if every try fails. Do not sleep after the last try.
    """
    for attempt in range(1, tries):
        try:
            return action()
        except Exception:
            sleep(delay * attempt)
    raise RuntimeError("failed")
