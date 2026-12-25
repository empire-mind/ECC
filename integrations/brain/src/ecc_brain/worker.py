"""A Deep Agent as the hands of the brain. It works; it does not decide when it is done."""

import re
from collections.abc import Sequence
from pathlib import Path

from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends import CompositeBackend, FilesystemBackend
from langchain_core.language_models import BaseChatModel

from .graph import Worker, WorkOrder
from .sandbox import GuardedSandbox

DEFAULT_SKILLS = ("verification-loop",)
_PROMPT = """You fix code inside a disposable sandbox. The project is in {project}.
Read the relevant files, make the smallest change that solves the task, then run the check.
Never edit the check or its tests. Finish with one or two sentences on what you changed."""


def _brief(order: WorkOrder) -> str:
    parts = [f"Task: {order.task}", f"Check that must pass: {order.check}"]
    if order.lessons:
        parts.append("Lessons that have helped before:\n- " + "\n- ".join(order.lessons))
    if order.feedback:
        parts.append(f"Your last attempt failed the check with:\n{order.feedback}")
    return "\n\n".join(parts)


def deep_agent_worker(
    model: BaseChatModel,
    sandbox: GuardedSandbox,
    *,
    skills_root: Path,
    skills: Sequence[str] = DEFAULT_SKILLS,
    project: str = "/sandbox/project",
    step_limit: int = 60,
) -> Worker:
    """Mount only the named ECC skills, read-only. The model sees names until it reads one."""
    routes = {}
    for name in skills:
        folder = skills_root / name
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) or not (folder / "SKILL.md").is_file():
            raise ValueError(f"unknown skill: {name!r}")
        routes[f"/skills/{name}/"] = FilesystemBackend(root_dir=folder, virtual_mode=True)
    agent = create_deep_agent(
        model,
        system_prompt=_PROMPT.format(project=project),
        backend=CompositeBackend(default=sandbox, routes=routes),
        skills=list(routes),
        permissions=[
            FilesystemPermission(
                operations=["write"], paths=[f"{r}**" for r in routes], mode="deny"
            )
        ],
        # Without this the agent's full transcript would be saved in the brain's database.
        checkpointer=False,
    )

    def work(order: WorkOrder) -> str:
        result = agent.invoke(
            {"messages": [{"role": "user", "content": _brief(order)}]},
            {"recursion_limit": step_limit},
        )
        return result["messages"][-1].text

    return work
