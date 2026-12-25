"""Judge a shell command before it runs.

This is a seat belt, not the wall. A determined program can hide a push inside a script, so the
sandbox must hold no git credentials and no open network. The guard stops honest mistakes early,
turns outward actions into a question for a person, and refuses what it cannot parse.
"""

import re
import shlex
from dataclasses import dataclass
from enum import Enum


class Decision(Enum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reason: str = ""


_ALLOW = Verdict(Decision.ALLOW)
_ORDER = [Decision.ALLOW, Decision.ASK, Decision.DENY]
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
_WRAPPERS = {"sudo", "env", "command", "exec", "nohup", "time", "xargs", "nice", "timeout", "eval"}
_GIT_VALUE_FLAGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
_ASSIGNMENT = re.compile(r"^\w+\+?=")
_HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?^\s*\2\s*$", re.S | re.M)
_SUBSHELL = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")

_OUTWARD = {
    ("npm", "publish"), ("pnpm", "publish"), ("yarn", "publish"), ("cargo", "publish"),
    ("twine", "upload"), ("docker", "push"), ("podman", "push"), ("terraform", "apply"),
    ("terraform", "destroy"), ("helm", "install"), ("helm", "upgrade"), ("vercel", "deploy"),
}  # fmt: skip
_OUTWARD_PROGRAMS = {"gh", "kubectl", "ssh", "scp", "aws", "gcloud", "az", "op"}


def _strictest(verdicts: list[Verdict]) -> Verdict:
    return max(verdicts, key=lambda v: _ORDER.index(v.decision), default=_ALLOW)


def _judge_push(args: list[str]) -> Verdict:
    for arg in args:
        short = re.fullmatch(r"-[a-zA-Z]+", arg)
        if (
            arg.startswith(("--force", "--mirror", "--delete", "--prune"))
            or (short and set(arg) & {"f", "d"})
            or arg.startswith(("+", ":"))
        ):
            return Verdict(Decision.DENY, "this push can overwrite or delete remote history")
    return Verdict(Decision.ASK, "pushing sends work outside the sandbox")


def _judge_words(words: list[str]) -> Verdict:
    while words and (_ASSIGNMENT.match(words[0]) or words[0] in {"!", "{", "then", "do", "else"}):
        words = words[1:]
    if not words:
        return _ALLOW
    program, args = words[0].rsplit("/", 1)[-1], words[1:]

    if program in _WRAPPERS:
        # Options of the wrapper may take values, so judge from every later word.
        return _strictest(
            [_judge_words(args[i:]) for i in range(len(args))]
            + ([judge(" ".join(args))] if program == "eval" else [])
        )
    if program in _SHELLS:
        for i, arg in enumerate(args[:-1]):
            if re.fullmatch(r"-[a-z]*c[a-z]*", arg):
                return judge(args[i + 1])
        return _ALLOW
    if program == "git":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in _GIT_VALUE_FLAGS else 1
        return _judge_push(args[i + 1 :]) if args[i : i + 1] == ["push"] else _ALLOW
    if program == "gh" and ("--admin" in args or args[:2] == ["repo", "delete"]):
        return Verdict(Decision.DENY, "this bypasses review or deletes a repository")
    if program in _OUTWARD_PROGRAMS or (program, *args[:1]) in _OUTWARD:
        return Verdict(Decision.ASK, f"{program} acts outside the sandbox")
    return _ALLOW


def judge(command: str) -> Verdict:
    """Return the strictest verdict for any part of ``command``."""
    command = _HEREDOC.sub(r"\3\n", command)
    verdicts = [judge(a or b) for a, b in _SUBSHELL.findall(command)]
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars="();<>|&`")
    lexer.whitespace_split = True
    lexer.commenters = ""
    words: list[str] = []
    try:
        for token in lexer:
            if token and set(token) <= set("();|&`"):
                verdicts.append(_judge_words(words))
                words = []
            else:
                words.append(token)
    except ValueError:
        if re.search(r"\b(push|publish|gh)\b", command):
            return Verdict(Decision.DENY, "the command could not be parsed")
        return _strictest(verdicts)
    verdicts.append(_judge_words(words))
    return _strictest(verdicts)
