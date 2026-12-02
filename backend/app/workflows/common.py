"""Pieces shared by the review and issue workflows."""

import asyncio
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from app.agents.base import AgentRunner
from app.core.models import HistoryEntry
from app.core.workspace import Workspace
from app.runs.events import Emitter


class WorkflowError(Exception):
    """A step failed; the message is meant for the user."""


_repo_locks: dict[str, asyncio.Lock] = {}


def repo_lock(project: str) -> asyncio.Lock:
    """One run at a time per cloned repo: a checkout changes the shared working tree,
    so it must stay stable while the agent reads it."""
    return _repo_locks.setdefault(project, asyncio.Lock())


@asynccontextmanager
async def step(emit: Emitter, name: str, label: str) -> AsyncIterator[dict[str, Any]]:
    """Emit step.started/completed/failed around a block. Put completion details in the
    yielded dict."""
    await emit("step.started", step=name, label=label)
    info: dict[str, Any] = {}
    try:
        yield info
    except asyncio.CancelledError:
        raise
    except Exception as e:
        await emit("step.failed", step=name, label=label, error=str(e))
        if isinstance(e, WorkflowError):
            raise
        raise WorkflowError(f"{label} failed: {e}") from e
    await emit("step.completed", step=name, label=label, **info)


def neutralize_tag(text: str | None, tag: str) -> str:
    """Stop untrusted text from closing the delimiter tag it is wrapped in."""
    return re.sub(rf"</\s*{tag}", f"<\\/{tag}", text or "", flags=re.IGNORECASE)


async def run_with_events[T: HistoryEntry](
    emit: Emitter, kind: str, url: str, account: str | None, body: Callable[[], Awaitable[T]]
) -> T:
    """Wrap a workflow: run.started → body → run.completed / run.failed / run.cancelled."""
    await emit("run.started", kind=kind, url=url, account=account)
    try:
        entry = await body()
    except asyncio.CancelledError:
        await asyncio.shield(emit("run.cancelled"))
        raise
    except Exception as e:
        await emit("run.failed", error=str(e))
        raise
    await emit("run.completed", kind=kind, id=entry.id, agent=entry.agent)
    return entry


def resolve_runner(ws: Workspace, runner: AgentRunner | None) -> AgentRunner:
    from app.agents.registry import get_runner

    return runner or get_runner(ws)
