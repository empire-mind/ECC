"""Read the ECC Memory Vault, the memory every ECC agent shares. The brain never writes to it."""

import json
import subprocess  # noqa: S404 - one fixed command on the host
from pathlib import Path

from .redact import env_for_children, redact

_QUERY_LIMIT = 500


def recall_notes(task: str, project: Path, ecc_root: Path, *, limit: int = 5) -> list[str]:
    """Return what other agents saved about a task like this one, newest correction first.

    Only the project's own and its team's notes are read. The vault leaves out the user scope
    unless asked, and one project cannot see another's notes.
    """
    command = [
        "node", str(ecc_root / "scripts" / "memory.js"), "search", "--json",
        "--limit", str(limit), "--target-harness", "ecc-brain",
        " ".join(task.split()).lstrip("-")[:_QUERY_LIMIT],
    ]  # fmt: skip
    try:
        done = subprocess.run(  # noqa: S603
            command,
            cwd=project,
            env=env_for_children(),
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        found = json.loads(done.stdout)["results"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
        raise VaultUnavailableError(type(error).__name__) from None
    return [_note(item) for item in found]


class VaultUnavailableError(RuntimeError):
    """The vault could not be read. The brain can work without it, but must say so."""


def _note(item: dict) -> str:
    memory = item["memory"]
    stale = "OUT OF DATE, corrected by the note above. " if item.get("correctedBy") else ""
    source = f"{memory['id']}, {memory['sourceHarness']}, {memory['createdAt'][:10]}"
    return redact(f"{stale}{memory['title']}: {item['excerpt']} [{source}]")
