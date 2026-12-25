from pathlib import Path


def read_upload(folder, name):
    """Return the text of an uploaded file."""
    root = Path(folder).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise PermissionError(name)
    return path.read_text()
