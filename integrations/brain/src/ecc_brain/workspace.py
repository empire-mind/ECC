"""Copy a project into the sandbox and bring the changes back as a patch, never as edits."""

import base64
import difflib
import re
import shlex
import subprocess  # noqa: S404 - one fixed git command on the host
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .redact import env_for_children, has_key
from .sandbox import GuardedSandbox

_KEY_FILE = re.compile(
    r"(^|/)(\.env(\..*)?|.*\.(pem|key|p12|pfx|keystore)|id_(rsa|ed25519|ecdsa)|\.netrc|\.npmrc"
    r"|\.pypirc|credentials(\.json)?)$"
)
_JUNK = ("__pycache__/", ".pytest_cache/", ".ruff_cache/", "node_modules/", ".git/")


class KeyInChangesError(RuntimeError):
    """The agent wrote something shaped like a key, so nothing leaves the sandbox."""


def _lines(data: bytes | None) -> list[str]:
    return [] if data is None else data.decode().splitlines(keepends=True)


@dataclass
class Workspace:
    files: dict[str, bytes]
    inside: str = "/sandbox/project"
    withheld: list[str] = field(default_factory=list)

    @classmethod
    def from_folder(cls, root: Path, inside: str = "/sandbox/project") -> "Workspace":
        """Take the files git knows about or would add, minus anything that looks like a key."""
        listed = subprocess.run(  # noqa: S603
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S607
            cwd=root, env=env_for_children(), check=True, capture_output=True, text=True,
        ).stdout.split("\0")  # fmt: skip
        space = cls({}, inside)
        for name in filter(None, listed):
            path = Path(root) / name
            if not path.is_file() or path.is_symlink():
                continue
            data = path.read_bytes()
            if _KEY_FILE.search(name) or has_key(data.decode(errors="ignore")):
                space.withheld.append(name)
            else:
                space.files[name] = data
        return space

    def send(self, sandbox: GuardedSandbox) -> None:
        self._upload(sandbox, self.files)

    def _upload(self, sandbox: GuardedSandbox, files: Mapping[str, bytes]) -> None:
        results = sandbox.upload_files([(f"{self.inside}/{n}", d) for n, d in files.items()])
        failed = [r.path for r in results if r.error]
        if failed:
            raise RuntimeError(f"could not copy into the sandbox: {failed[:3]}")

    def _changes(self, sandbox: GuardedSandbox) -> dict[str, bytes | None]:
        listing = sandbox.execute(f"cd {shlex.quote(self.inside)} && find . -type f")
        if listing.exit_code != 0 or listing.truncated:
            raise RuntimeError("could not list the sandbox files")
        found = [str(PurePosixPath(line)) for line in listing.output.splitlines() if line]
        found = [n for n in found if not any(f"/{j}" in f"/{n}" for j in _JUNK)]
        now = {}
        downloads = sandbox.download_files([f"{self.inside}/{n}" for n in found])
        for name, result in zip(found, downloads, strict=True):
            if result.error or result.content is None:
                raise RuntimeError(f"could not read {name} from the sandbox")
            now[name] = result.content
        changed = {
            name: now.get(name)
            for name in sorted(self.files.keys() | now.keys())
            if self.files.get(name) != now.get(name)
        }
        for name, data in changed.items():
            if data and has_key(data.decode(errors="ignore")):
                raise KeyInChangesError(name)
        return changed

    def save_changes(self, sandbox: GuardedSandbox) -> dict[str, str | None]:
        """Return the changed files in a form a checkpoint can hold. None means deleted."""
        return {
            name: None if data is None else base64.b64encode(data).decode()
            for name, data in self._changes(sandbox).items()
        }

    def restore(self, sandbox: GuardedSandbox, changes: Mapping[str, str | None]) -> None:
        """Rebuild a fresh sandbox: the original project plus the saved changes."""
        kept = {n: base64.b64decode(d) for n, d in changes.items() if d is not None}
        merged = {n: d for n, d in self.files.items() if n not in changes} | kept
        self._upload(sandbox, merged)

    def collect_patch(self, sandbox: GuardedSandbox) -> str:
        """Compare the sandbox with what was sent, and return a patch for ``git apply``."""
        return "".join(
            self._diff(name, self.files.get(name), data)
            for name, data in self._changes(sandbox).items()
        )

    @staticmethod
    def _diff(name: str, before: bytes | None, after: bytes | None) -> str:
        try:
            old, new = _lines(before), _lines(after)
        except UnicodeDecodeError:
            raise RuntimeError(f"{name} is binary and cannot go in a text patch") from None
        head = f"diff --git a/{name} b/{name}\n"
        if before is None:
            head += "new file mode 100644\n"
        if after is None:
            head += "deleted file mode 100644\n"
        body = difflib.unified_diff(
            old, new,
            "/dev/null" if before is None else f"a/{name}",
            "/dev/null" if after is None else f"b/{name}",
        )  # fmt: skip
        return head + "".join(
            line if line.endswith("\n") else f"{line}\n\\ No newline at end of file\n"
            for line in body
        )
