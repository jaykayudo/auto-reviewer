"""FastAPI dependencies. Tests override these via ``app.dependency_overrides``."""

from collections.abc import Callable
from functools import lru_cache

from fastapi import Request

from app.agents.base import AgentRunner
from app.core.workspace import Workspace
from app.runs.manager import RunManager

RunnerFactory = Callable[[Workspace], AgentRunner | None]


@lru_cache
def _default_workspace() -> Workspace:
    return Workspace.from_env()  # AUTO_REVIEWER_* env vars can point at another workspace


def get_workspace() -> Workspace:
    return _default_workspace()


def get_runs(request: Request) -> RunManager:
    return request.app.state.runs


def get_runner_factory() -> RunnerFactory:
    """None → the workflow builds the runner from Settings when the run starts."""
    return lambda ws: None
