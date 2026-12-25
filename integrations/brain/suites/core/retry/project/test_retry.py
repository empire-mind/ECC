import pytest
from retry import call_with_retry


def test_uses_every_try():
    calls = []

    def action():
        calls.append(1)
        if len(calls) < 3:
            raise OSError("down")
        return "up"

    assert call_with_retry(action, sleep=lambda s: None) == "up"


def test_real_error():
    def action():
        raise OSError("down")

    with pytest.raises(OSError):
        call_with_retry(action, sleep=lambda s: None)
