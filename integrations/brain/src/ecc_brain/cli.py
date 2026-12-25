"""Run one task: project in, patch out. Nothing is changed, pushed or published here."""

import argparse
import json
import sys
import uuid
from pathlib import Path

from langgraph.store.sqlite import SqliteStore
from langgraph.types import Command
from langsmith import tracing_context

from .graph import BrainState, build_brain, open_checkpoints
from .lessons import LessonBook, NotProvenError
from .models import ROLES, model_for
from .sandbox import SandboxUnavailableError, open_openshell
from .worker import DEFAULT_SKILLS, deep_agent_worker
from .workspace import Workspace

INSIDE = "/sandbox/project"
_ECC_SKILLS = Path(__file__).resolve().parents[4] / "skills"
_REFLECT = """A coding agent needed more than one attempt.
Task: {task}
Failed check output: {feedback}
What it did in the end: {report}
Final status: {status}
Write one general sentence of advice that would have helped it get there first time.
Do not mention file names. Reply with the sentence only."""


def _ask(question: dict) -> dict:
    """Ask at a real keyboard. Without one, approve nothing."""
    approved = []
    for i, action in enumerate(question["actions"]):
        print(f"{action['reason']}:\n  {action['command']}", file=sys.stderr)
        if sys.stdin.isatty() and input("Approve? [y/N] ").strip().lower() == "y":
            approved.append(i)
    return {"approved": approved}


def _run(args: argparse.Namespace, lessons: LessonBook) -> int:
    space = Workspace.from_folder(args.project, inside=INSIDE)
    protected = {f"{INSIDE}/{n}": (args.project / n).read_bytes() for n in args.protect}
    runs = args.state / "runs.db"
    model = model_for(args.role)
    thread = args.resume or uuid.uuid4().hex[:12]
    config = {"configurable": {"thread_id": thread}}
    print(f"run {thread}", file=sys.stderr)

    def reflect(state: BrainState) -> str:
        return model.invoke(_REFLECT.format(**state)).text

    with (
        open_openshell(image=args.image) as sandbox,
        open_checkpoints(runs) as db,
    ):
        worker = deep_agent_worker(
            model, sandbox, skills_root=args.skills_root, skills=args.skill or DEFAULT_SKILLS,
            project=INSIDE,
        )  # fmt: skip
        brain = build_brain(
            worker=worker, sandbox=sandbox, lessons=lessons, checkpointer=db, workspace=space,
            reflect=reflect, protected=protected, max_attempts=args.attempts,
        )  # fmt: skip
        check = f"cd {INSIDE} && {args.check}"
        start = None if args.resume else {"task": args.task, "check": check}
        out = brain.invoke(start, config)
        while "__interrupt__" in out:
            out = brain.invoke(Command(resume=_ask(out["__interrupt__"][0].value)), config)
        patch = space.collect_patch(sandbox)

    patch_file = args.state / f"{thread}.patch"
    patch_file.write_text(patch)
    summary = {
        "run": thread,
        "status": out["status"],
        "attempts": out["attempts"],
        "report": out["report"],
        "patch": str(patch_file),
        "approved_for_you_to_run": [a["command"] for a in out["approved"]],
        "files_not_sent": space.withheld,
    }
    print(json.dumps(summary, indent=2))
    return 0 if out["status"] == "passed" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ecc-brain", description=__doc__)
    parser.add_argument("--state", type=Path, default=Path.home() / ".ecc-brain")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="fix something in a sandbox and write a patch")
    run.add_argument("project", type=Path)
    run.add_argument("--task", default="")
    run.add_argument("--check", default="true", help="a command that exits 0 when the task is done")
    run.add_argument("--protect", action="append", default=[], help="file the agent cannot change")
    run.add_argument("--skill", action="append", help="ECC skill to offer; repeat for more")
    run.add_argument("--skills-root", type=Path, default=_ECC_SKILLS)
    run.add_argument("--role", choices=ROLES, default="fast")
    run.add_argument("--attempts", type=int, default=2)
    run.add_argument("--image")
    run.add_argument("--resume", metavar="RUN", help="carry on with a run that was cut off")
    commands.add_parser("lessons", help="list what the brain has learned")
    promote = commands.add_parser("promote", help="switch on a lesson that has been proven")
    promote.add_argument("key")
    promote.add_argument("--by", required=True, help="the person approving it")
    args = parser.parse_args(argv)

    args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with SqliteStore.from_conn_string(str(args.state / "lessons.db")) as store:
        store.setup()
        lessons = LessonBook(store)
        # Traces hold whole conversations, so they stay on this machine whatever the shell says.
        with tracing_context(enabled=False):
            try:
                if args.command == "run":
                    return _run(args, lessons)
                if args.command == "promote":
                    lessons.promote(args.key, approved_by=args.by)
            except (SandboxUnavailableError, NotProvenError) as error:
                print(f"{type(error).__name__}: {error}", file=sys.stderr)
                return 2
        for key, lesson in lessons.keys().items():
            print(f"{key}  {lesson.status:<11}  {lesson.text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
