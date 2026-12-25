"""Run one task: project in, patch out. Nothing is changed, pushed or published here."""

import argparse
import json
import sys
import uuid
from dataclasses import asdict
from pathlib import Path

from langgraph.store.sqlite import SqliteStore
from langgraph.types import Command
from langsmith import tracing_context

from .budget import Budget
from .graph import BrainState, Worker, build_brain, open_checkpoints
from .lessons import Case, LessonBook, NotProvenError
from .models import ROLES, model_for
from .review import Reviewer, model_reviewer
from .runlog import RunLog, summarise
from .sandbox import GuardedSandbox, SandboxUnavailableError, open_openshell
from .skills import pick_skills
from .spend import SpendLedger, SpendLimitError, SpendRules, ended_by_limit
from .suite import Result, SuiteCase, load_suite, run_case, score
from .vault import VaultUnavailableError, recall_notes
from .worker import DEFAULT_SKILLS, deep_agent_worker, escalate
from .workspace import Workspace

INSIDE = "/sandbox/project"
_ECC = Path(__file__).resolve().parents[4]
_ECC_SKILLS = _ECC / "skills"
_REFLECT = """A coding agent needed more than one attempt.
Task: {task}
What went wrong: {setback}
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


def _worker(args: argparse.Namespace, sandbox: GuardedSandbox, task: str, budget: Budget) -> Worker:
    roles = [args.role, args.retry_role] if args.retry_role else [args.role]
    skills = args.skill or pick_skills(task, args.skills_root) or DEFAULT_SKILLS
    return escalate(
        [
            deep_agent_worker(
                model_for(role), sandbox, skills_root=args.skills_root, skills=skills,
                project=INSIDE, budget=budget,
            )
            for role in roles
        ]
    )  # fmt: skip


def _reviewer(args: argparse.Namespace, budget: Budget) -> Reviewer | None:
    if args.no_review:
        return None
    role = args.review_role or args.retry_role or args.role
    return model_reviewer(model_for(role), callbacks=[budget])


def _notes(args: argparse.Namespace, task: str) -> list[str]:
    if args.no_memory:
        return []
    try:
        return recall_notes(task, args.project, _ECC)
    except VaultUnavailableError as error:
        print(f"shared memory was not read ({error})", file=sys.stderr)
        return []


def _budget(args: argparse.Namespace, log: RunLog) -> Budget:
    seconds = args.max_minutes * 60 if args.max_minutes else None
    return Budget(max_tokens=args.max_tokens, max_seconds=seconds, log=log)


def _run(args: argparse.Namespace, lessons: LessonBook) -> int:
    space = Workspace.from_folder(args.project, inside=INSIDE)
    protected = {f"{INSIDE}/{n}": (args.project / n).read_bytes() for n in args.protect}
    thread = args.resume or uuid.uuid4().hex[:12]
    config = {"configurable": {"thread_id": thread}}
    log = RunLog(args.state / f"{thread}.jsonl")
    print(f"run {thread}", file=sys.stderr)

    def reflect(state: BrainState) -> str:
        return model_for(args.role).invoke(_REFLECT.format(**state)).text

    with (
        open_openshell(image=args.image) as sandbox,
        open_checkpoints(args.state / "runs.db") as db,
    ):
        sandbox.log = log
        budget = _budget(args, log)
        brain = build_brain(
            worker=_worker(args, sandbox, args.task, budget), sandbox=sandbox,
            lessons=lessons, checkpointer=db, workspace=space, reflect=reflect,
            protected=protected, max_attempts=args.attempts, log=log,
            review=_reviewer(args, budget), notes=lambda task: _notes(args, task),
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
        "stopped": out.get("stopped", ""),
        "doubts": out.get("doubts", ""),
        "report": out["report"],
        "patch": str(patch_file),
        "approved_for_you_to_run": [a["command"] for a in out["approved"]],
        "files_not_sent": space.withheld,
    }
    print(json.dumps(summary, indent=2))
    return 0 if out["status"] == "passed" else 1


def _measure(args: argparse.Namespace, case: SuiteCase, given: list[str], log: RunLog) -> Result:
    """One case in its own new sandbox, with its own budget."""
    with open_openshell(image=args.image) as sandbox:
        sandbox.log = log
        budget = _budget(args, log)
        result = run_case(
            case, sandbox, _worker(args, sandbox, case.task, budget), inside=INSIDE, lessons=given,
            attempts=args.attempts, log=log, review=_reviewer(args, budget),
        )  # fmt: skip
    print(f"{'pass' if result.passed else 'FAIL'}  {result}", file=sys.stderr)
    return result


def _eval(args: argparse.Namespace, lessons: LessonBook) -> int:
    cases = [c for c in load_suite(args.suite) if not args.only or c.name in args.only]
    name = f"eval-{uuid.uuid4().hex[:8]}"
    log = RunLog(args.state / f"{name}.jsonl")
    results = []
    for case in cases:
        result = _measure(args, case, lessons.recall(case.task), log)
        if ended_by_limit(result.stopped):
            print(result.stopped, file=sys.stderr)
            break
        results.append(result)
    # A case that ran out of money is not a case the brain got wrong.
    not_run = [case.name for case in cases[len(results) :]]
    report = {
        "score": score(results),
        "not_run": not_run,
        "work": summarise(log.path) if log.path.exists() else {},
    }
    saved = args.state / f"{name}.json"
    saved.write_text(json.dumps(report | {"results": [asdict(r) for r in results]}, indent=2))
    print(json.dumps(report | {"saved": str(saved)}, indent=2))
    return 1 if not_run else 0


def _spend() -> int:
    rules = SpendRules.from_env()
    limit = f" of US${rules.limit:.2f}" if rules else "; no limit is set"
    print(f"US${SpendLedger.default().spent():.2f} used{limit}")
    return 0


def _prove(args: argparse.Namespace, lessons: LessonBook) -> int:
    log = RunLog(args.state / f"prove-{args.key}.jsonl")

    def passed(case: SuiteCase, given: list[str]) -> bool:
        result = _measure(args, case, given, log)
        if ended_by_limit(result.stopped):
            raise SpendLimitError(result.stopped)  # half a comparison proves nothing
        return result.passed

    held_out = [
        Case(c.name, lambda given, c=c: passed(c, given))
        for c in load_suite(args.suite)
        if c.group == "held-out"
    ]
    if not held_out:
        raise ValueError(f"{args.suite} has no held-out cases")
    # One extra pass can be luck, so ask for two.
    report = lessons.evaluate(args.key, held_out, trials=args.trials, needed=2)
    print(json.dumps(asdict(report) | {"proven": report.proven}, indent=2))
    return 0 if report.proven else 1


def _model_options(parser: argparse.ArgumentParser, attempts: int) -> None:
    parser.add_argument("--skill", action="append", help="ECC skill to offer; default: best fit")
    parser.add_argument("--skills-root", type=Path, default=_ECC_SKILLS)
    parser.add_argument("--role", choices=ROLES, default="fast")
    parser.add_argument("--retry-role", choices=ROLES, help="stronger model for later attempts")
    parser.add_argument("--review-role", choices=ROLES, help="default: the strongest role in use")
    parser.add_argument("--no-review", action="store_true", help="trust the check alone")
    parser.add_argument("--attempts", type=int, default=attempts)
    parser.add_argument("--max-minutes", type=float, default=60)
    parser.add_argument("--max-tokens", type=int, default=2_000_000)
    parser.add_argument("--image")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ecc-brain", description=__doc__)
    parser.add_argument("--state", type=Path, default=Path.home() / ".ecc-brain")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="fix something in a sandbox and write a patch")
    run.add_argument("project", type=Path)
    run.add_argument("--task", default="")
    run.add_argument("--check", default="true", help="a command that exits 0 when the task is done")
    run.add_argument("--protect", action="append", default=[], help="file the agent cannot change")
    _model_options(run, attempts=2)
    run.add_argument("--no-memory", action="store_true", help="do not read the ECC Memory Vault")
    run.add_argument("--resume", metavar="RUN", help="carry on with a run that was cut off")
    show = commands.add_parser("show", help="add up what a run did, from its log")
    show.add_argument("run")
    evaluate = commands.add_parser("eval", help="score the brain on a folder of graded tasks")
    evaluate.add_argument("suite", type=Path)
    evaluate.add_argument("--only", action="append", help="case to run; repeat for more")
    _model_options(evaluate, attempts=2)
    teach = commands.add_parser("teach", help="suggest a lesson; it stays off until proven")
    teach.add_argument("text")
    prove = commands.add_parser("prove", help="test a lesson on held-out tasks, with and without")
    prove.add_argument("key")
    prove.add_argument("suite", type=Path)
    prove.add_argument("--trials", type=int, default=2)
    _model_options(prove, attempts=1)
    commands.add_parser("spend", help="show what paid models have cost so far, across all runs")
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
                if args.command == "eval":
                    return _eval(args, lessons)
                if args.command == "prove":
                    return _prove(args, lessons)
                if args.command == "show":
                    print(json.dumps(summarise(args.state / f"{args.run}.jsonl"), indent=2))
                    return 0
                if args.command == "spend":
                    return _spend()
                if args.command == "teach":
                    print(lessons.propose(args.text, source="a person"), "quarantined")
                    return 0
                if args.command == "promote":
                    lessons.promote(args.key, approved_by=args.by)
            except (SandboxUnavailableError, NotProvenError, SpendLimitError) as error:
                print(f"{type(error).__name__}: {error}", file=sys.stderr)
                return 2
        for key, lesson in lessons.keys().items():
            print(f"{key}  {lesson.status:<11}  {lesson.text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
