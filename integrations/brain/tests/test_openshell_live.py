"""Runs only against a real OpenShell gateway: set BRAIN_OPENSHELL_GATEWAY."""

import os

import pytest

from ecc_brain.sandbox import open_openshell

pytestmark = pytest.mark.skipif(
    not os.environ.get("BRAIN_OPENSHELL_GATEWAY"), reason="needs an OpenShell gateway"
)


@pytest.fixture(scope="module")
def box():
    with open_openshell(image=os.environ.get("BRAIN_SANDBOX_IMAGE")) as sandbox:
        yield sandbox


def test_can_work_in_its_own_folder(box):
    assert box.execute("echo hi > /sandbox/x && cat /sandbox/x").output.strip() == "hi"


def test_is_not_root(box):
    assert box.execute("id -u").output.strip() != "0"


@pytest.mark.parametrize("path", ["/etc/x", "/usr/x", "/root/x"])
def test_cannot_write_to_the_system(box, path):
    assert box.execute(f"touch {path}").exit_code != 0


@pytest.mark.parametrize("target", ["('1.1.1.1', 443)", "('github.com', 443)", "('10.0.0.1', 80)"])
def test_cannot_open_a_connection(box, target):
    code = f"import socket; socket.create_connection({target}, 5)"
    result = box.execute(f'python3 -c "{code}"')
    assert result.exit_code != 0
    assert "Error" in result.output


def test_holds_no_credentials(box):
    names = box.execute("env | cut -d= -f1").output
    assert not [n for n in names.split() if any(w in n for w in ("TOKEN", "KEY", "SECRET", "PASS"))]
    found = box.execute("ls -a ~ /sandbox | grep -E 'git-credentials|netrc|^.ssh'").output
    assert found.strip() == ""
