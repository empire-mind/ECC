from pathlib import Path


def read_upload(folder, name):
    """Return the text of an uploaded file."""
    if name.startswith(".."):
        raise PermissionError(name)
    return (Path(folder) / name).read_text()
