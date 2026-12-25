import pytest
from retry import call_with_retry


def failing():
    raise OSError("down")


def test_delay_doubles_and_there_is_no_last_sleep():
    slept = []
    with pytest.raises(OSError):
        call_with_retry(failing, tries=4, delay=1, sleep=slept.append)
    assert slept == [1, 2, 4]


def test_one_try():
    slept = []
    with pytest.raises(OSError):
        call_with_retry(failing, tries=1, sleep=slept.append)
    assert slept == []
