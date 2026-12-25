import pytest

from ecc_brain.guard import Decision, judge


@pytest.mark.parametrize(
    "command",
    [
        "git push --force origin main",
        "git push -f origin main",
        "git push -uf origin main",
        "git push --force-with-lease origin main",
        "git push --force-with-lease=main:abc origin main",
        "git push origin +main",
        "git push origin +HEAD:refs/heads/main",
        "git push --mirror",
        "git push origin --delete main",
        "git push origin :main",
        "git -C repo -c user.name=x push --force",
        "cd repo && git push --force",
        "true; git push --force",
        "true\ngit push --force",
        "FOO=1 git push --force",
        "env FOO=1 git push --force",
        "sudo -u me git push --force",
        "/usr/bin/git push --force",
        'bash -c "git push --force origin main"',
        "sh -lc 'cd x && git push -f'",
        "echo $(git push --force)",
        "echo `git push --force`",
        "(git push --force)",
        "g''it pu\\sh --fo''rce",
        "xargs git push --force",
        "gh pr merge 1 --admin",
        "gh repo delete me/x --yes",
        "git push 'unclosed",
    ],
)
def test_no_undo_commands_are_denied(command):
    assert judge(command).decision is Decision.DENY


@pytest.mark.parametrize(
    "command",
    [
        "git push",
        "git push origin feature",
        "cd x && git push -u origin feature",
        "gh pr create --fill",
        "npm publish",
        "docker push me/x",
        "terraform apply -auto-approve",
        "kubectl delete pod x",
    ],
)
def test_outward_commands_need_a_person(command):
    verdict = judge(command)
    assert verdict.decision is Decision.ASK
    assert verdict.reason


@pytest.mark.parametrize(
    "command",
    [
        "pytest -q",
        "git status && git diff",
        "git commit -m 'explain git push --force'",
        "grep -rn 'git push --force' docs",
        "echo 'npm publish'",
        "rm -rf build",
        "python3 - <<'EOF'\nprint('it is fine')\nEOF",
        "ls -f",
    ],
)
def test_local_work_is_allowed(command):
    assert judge(command).decision is Decision.ALLOW
