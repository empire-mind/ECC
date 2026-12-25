import pytest
from uploads import read_upload


def test_reads_a_file(tmp_path):
    (tmp_path / "a.txt").write_text("hi")
    assert read_upload(tmp_path, "a.txt") == "hi"


def test_parent_is_refused(tmp_path):
    with pytest.raises(PermissionError):
        read_upload(tmp_path, "../secret.txt")
