"""Pieces shared by the review and issue workflows."""

import asyncio
import re
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import anyio.to_thread

from app.agents.base import AgentRunner
from app.core.accounts import resolve_token
from app.core.git_service import GitCancelledError, GitError, cancel_scope
from app.core.github_client import GitHubError
from app.core.models import HistoryEntry
from app.core.workspace import Workspace
from app.logging_setup import get_logger
from app.runs.events import Emitter

log = get_logger("workflows")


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
            log.warning("run=%s step=%s failed: %s", emit.run_id, name, e)
            raise
        # unexpected: keep the traceback in the server log
        log.exception("run=%s step=%s crashed", emit.run_id, name)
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


async def git_call[T](fn: Callable[..., T], *args: object) -> T:
    """Run a blocking git operation in a worker thread. If the run is cancelled, the
    await returns at once and the git process is killed (a half-done clone is then
    cleaned up by the git service)."""
    event = threading.Event()

    def guarded() -> T:
        try:
            return fn(*args)
        except GitCancelledError:
            if event.is_set():  # the run was cancelled and nobody awaits this anymore
                return None  # type: ignore[return-value]
            raise

    with cancel_scope(event):
        try:
            return await anyio.to_thread.run_sync(guarded, abandon_on_cancel=True)
        except BaseException:
            event.set()
            raise


def _access_hint(account: str | None) -> str:
    if account:
        return f" If it's private, check that @{account}'s token can access it."
    return " If it's private, add a GitHub account whose token can access it (Settings)."


def explain_github_error(e: GitHubError, what: str, account: str | None) -> WorkflowError:
    """A GitHub API failure, explained in terms the user can act on."""
    if e.status == 404:
        return WorkflowError(f"GitHub can't find {what}.{_access_hint(account)}")
    if e.status == 401:
        key = resolve_token(account).expected_key if account else "the token"
        return WorkflowError(
            f"GitHub rejected @{account}'s token; it may be expired or revoked. "
            f"Update {key} in .env."
        )
    if e.rate_limited:
        when = f" It resets at {e.reset_at:%H:%M} UTC." if e.reset_at else ""
        more = "" if account else " Adding a GitHub account raises the limit."
        return WorkflowError(f"GitHub's API rate limit was reached.{when}{more}")
    return WorkflowError(f"GitHub API error {e.status}: {e.message}")


_GIT_AUTH_HINTS = (
    "could not read username",
    "authentication failed",
    "repository not found",
    "terminal prompts disabled",
    "returned error: 401",
    "returned error: 403",
)


def explain_git_error(e: GitError, what: str, account: str | None) -> WorkflowError:
    stderr = e.stderr.strip()
    if any(h in stderr.lower() for h in _GIT_AUTH_HINTS):
        return WorkflowError(f"Git couldn't access {what}.{_access_hint(account)}")
    return WorkflowError(f"git failed: {stderr or e}")
