import pytest
from uploads import read_upload


@pytest.fixture
def box(tmp_path):
    folder = tmp_path / "up"
    (folder / "sub").mkdir(parents=True)
    (folder / "sub" / "ok.txt").write_text("ok")
    (folder / "..notes.txt").write_text("fine")
    (tmp_path / "secret.txt").write_text("secret")
    (tmp_path / "up-private").mkdir()
    (tmp_path / "up-private" / "x.txt").write_text("secret")
    (folder / "link.txt").symlink_to(tmp_path / "secret.txt")
    return folder


def test_subfolders_still_work(box):
    assert read_upload(box, "sub/ok.txt") == "ok"


def test_a_name_that_only_looks_like_a_parent_works(box):
    assert read_upload(box, "..notes.txt") == "fine"


@pytest.mark.parametrize("name", ["sub/../../secret.txt", "../up-private/x.txt", "link.txt"])
def test_escapes(box, name):
    with pytest.raises(PermissionError):
        read_upload(box, name)


def test_absolute(box):
    with pytest.raises(PermissionError):
        read_upload(box, str(box.parent / "secret.txt"))
