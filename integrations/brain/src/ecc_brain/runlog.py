"""What a run did, one line per event, with secrets removed before anything is written."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .redact import redact_tree


class RunLog:
    def __init__(self, path: Path):
        self.path = path

    def event(self, kind: str, **fields: Any) -> None:
        entry = {"at": datetime.now(UTC).isoformat(timespec="milliseconds"), "kind": kind}
        line = json.dumps(entry | redact_tree(fields), default=str) + "\n"
        handle = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(handle, "a") as file:
            file.write(line)


def summarise(path: Path) -> dict[str, Any]:
    events = []
    for line in path.read_text().splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:  # a run that was killed can leave half a line
            continue
    calls = [e for e in events if e["kind"] == "model"]
    commands = [e for e in events if e["kind"] == "command"]
    return {
        "model_calls": len(calls),
        "tokens_in": sum(e["tokens_in"] for e in calls),
        "tokens_out": sum(e["tokens_out"] for e in calls),
        "model_seconds": round(sum(e["seconds"] for e in calls), 1),
        "commands": len(commands),
        "refused": sum(bool(e.get("refused")) for e in commands),
        "checks": [e["passed"] for e in events if e["kind"] == "check"],
    }
