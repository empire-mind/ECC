"""Test doubles. FolderSandbox runs in a temp folder and is NOT isolated: tests only."""

import subprocess
from pathlib import Path

from deepagents.backends.protocol import (
    ExecuteResponse,
    FileDownloadResponse,
    FileUploadResponse,
)
from deepagents.backends.sandbox import BaseSandbox


class FolderSandbox(BaseSandbox):
    def __init__(self, root: Path):
        self.root = Path(root)
        self.commands: list[str] = []

    @property
    def id(self) -> str:
        return "folder"

    def execute(self, command, *, timeout=None):
        self.commands.append(command)
        done = subprocess.run(
            ["bash", "-c", command], cwd=self.root, capture_output=True, text=True, timeout=60
        )
        return ExecuteResponse(output=done.stdout + done.stderr, exit_code=done.returncode)

    def upload_files(self, files):
        for name, data in files:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return [FileUploadResponse(path=name) for name, _ in files]

    def download_files(self, paths):
        out = []
        for name in paths:
            path = self.root / name
            if path.is_file():
                out.append(FileDownloadResponse(path=name, content=path.read_bytes()))
            else:
                out.append(FileDownloadResponse(path=name, error="file_not_found"))
        return out
