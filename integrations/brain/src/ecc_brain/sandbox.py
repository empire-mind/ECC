"""The only door between an agent and a shell."""

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from deepagents.backends.protocol import ExecuteResponse, SandboxBackendProtocol
from deepagents.backends.sandbox import BaseSandbox

from .guard import Decision, judge
from .redact import redact, redact_tree
from .runlog import RunLog

_REFUSED = 126
DEFAULT_POLICY = Path(__file__).with_name("openshell-policy.yaml")


class SandboxUnavailableError(RuntimeError):
    """There is no isolated place to run. Never fall back to the host."""


class GuardedSandbox(SandboxBackendProtocol):
    """Judge commands, hold outward ones for a person, and clean what comes back."""

    def __init__(self, inner: BaseSandbox, log: RunLog | None = None):
        if not isinstance(inner, BaseSandbox):
            raise SandboxUnavailableError(f"{type(inner).__name__} is not an isolated sandbox")
        self._inner = inner
        self.log = log
        self._requests: list[dict[str, str]] = []

    @property
    def id(self) -> str:
        return self._inner.id

    def take_requests(self) -> list[dict[str, str]]:
        """Return, and forget, the commands that are waiting for a person."""
        requests, self._requests = self._requests, []
        return requests

    def execute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        began = time.monotonic()
        result = self._execute(command, timeout)
        if self.log:
            self.log.event(
                "command",
                command=redact(command)[:500],
                exit_code=result.exit_code,
                refused=result.exit_code == _REFUSED
                and result.output.startswith(("Refused:", "Not run:")),
                seconds=round(time.monotonic() - began, 2),
            )
        return result

    def _execute(self, command: str, timeout: int | None) -> ExecuteResponse:
        verdict = judge(command)
        if verdict.decision is Decision.DENY:
            return ExecuteResponse(f"Refused: {verdict.reason}.", exit_code=_REFUSED)
        if verdict.decision is Decision.ASK:
            request = {"command": redact(command), "reason": verdict.reason}
            if request not in self._requests:
                self._requests.append(request)
            return ExecuteResponse(
                f"Not run: {verdict.reason}. A person will be asked after this attempt. "
                "Carry on without it.",
                exit_code=_REFUSED,
            )
        if redact(command) != command:
            # OpenShell's gateway logs a preview of every command, so a key must not be in one.
            return ExecuteResponse(
                "Refused: the command contains what looks like a key.", exit_code=_REFUSED
            )
        result = self._inner.execute(command, timeout=timeout)
        result.output = redact(result.output)
        return result

    def read(self, *args: Any, **kwargs: Any) -> Any:
        return self._clean(self._inner.read(*args, **kwargs))

    def grep(self, *args: Any, **kwargs: Any) -> Any:
        return self._clean(self._inner.grep(*args, **kwargs))

    def ls(self, path: str) -> Any:
        return self._inner.ls(path)

    def glob(self, pattern: str, path: str | None = None) -> Any:
        return self._inner.glob(pattern, path)

    def write(self, *args: Any, **kwargs: Any) -> Any:
        return self._inner.write(*args, **kwargs)

    def edit(self, *args: Any, **kwargs: Any) -> Any:
        return self._inner.edit(*args, **kwargs)

    def delete(self, file_path: str) -> Any:
        return self._inner.delete(file_path)

    def upload_files(self, files: list[tuple[str, bytes]]) -> Any:
        return self._inner.upload_files(files)

    def download_files(self, paths: list[str]) -> Any:
        return self._inner.download_files(paths)

    @staticmethod
    def _clean(result: Any) -> Any:
        for field, value in vars(result).items():
            setattr(result, field, redact_tree(value))
        return result


@contextmanager
def open_openshell(
    *, policy: Path = DEFAULT_POLICY, image: str | None = None, wait_seconds: float = 120
) -> Iterator[GuardedSandbox]:
    """Create a throwaway OpenShell sandbox, or raise ``SandboxUnavailableError``."""
    endpoint = os.environ.get("BRAIN_OPENSHELL_GATEWAY")
    if not endpoint:
        raise SandboxUnavailableError("set BRAIN_OPENSHELL_GATEWAY, for example 127.0.0.1:8080")
    try:
        import yaml
        from google.protobuf.json_format import ParseDict
        from langchain_nvidia_openshell import OpenShellSandbox
        from openshell import SandboxClient
        from openshell._proto import openshell_pb2
    except ImportError as error:
        raise SandboxUnavailableError("install ecc-brain[openshell]") from error

    document = yaml.safe_load(policy.read_text())
    document["filesystem"] = document.pop("filesystem_policy")
    spec = openshell_pb2.SandboxSpec()
    ParseDict(document, spec.policy)
    image = image or os.environ.get("BRAIN_SANDBOX_IMAGE")
    if image:
        spec.template.image = image

    client = SandboxClient(endpoint)
    try:
        try:
            session = client.create_session(workspace="default", spec=spec)
        except Exception as error:
            raise SandboxUnavailableError(f"OpenShell gateway {endpoint}: {error}") from error
        name = session.sandbox.name
        try:
            client.wait_ready(name, workspace="default", timeout_seconds=wait_seconds)
            yield GuardedSandbox(OpenShellSandbox(sandbox=session, timeout=300))
        finally:
            client.delete(name, workspace="default")
    finally:
        client.close()
