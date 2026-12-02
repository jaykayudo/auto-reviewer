"""Helpers shared by tool modules: error translation and PR diff loading."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio.to_thread
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from app.core.diff_parser import ParsedDiff, parse_diff
from app.core.git_service import GitError, PathOutsideRepoError, pr_ref
from app.core.github_client import GitHubError, PullRequest
from app.core.url_parser import (
    InvalidGitHubURL,
    IssueRef,
    PRRef,
    RepoRef,
    parse_issue_url,
    parse_pr_url,
    parse_repo_url,
)
from app.mcp_server.context import ServerContext

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
READ_ONLY_REMOTE = ToolAnnotations(read_only_hint=True, open_world_hint=True)
LOCAL_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True)
SAVE_DRAFT = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
PUBLISH = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True)


async def in_thread[T](fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run blocking (git/file) work off the event loop, translating expected errors."""
    try:
        return await anyio.to_thread.run_sync(lambda: fn(*args, **kwargs))
    except GitError as e:
        raise ToolError(f"git failed: {e.stderr.strip() or e}") from e
    except PathOutsideRepoError as e:
        raise ToolError(str(e)) from e
    except FileNotFoundError as e:
        raise ToolError(f"File not found: {e.args[0] if e.args else e}") from e
    except IsADirectoryError as e:
        raise ToolError("That path is a directory; use list_files instead") from e


def github_error(e: GitHubError) -> ToolError:
    hint = ""
    if e.rate_limited:
        hint = " (rate limited" + (f" until {e.reset_at:%H:%M} UTC" if e.reset_at else "") + ")"
    return ToolError(f"GitHub API error {e.status}: {e.message}{hint}")


def pr(url: str) -> PRRef:
    try:
        return parse_pr_url(url)
    except InvalidGitHubURL as e:
        raise ToolError(str(e)) from e


def issue(url: str) -> IssueRef:
    try:
        return parse_issue_url(url)
    except InvalidGitHubURL as e:
        raise ToolError(str(e)) from e


def repo(url: str) -> RepoRef:
    try:
        return parse_repo_url(url)
    except InvalidGitHubURL as e:
        raise ToolError(str(e)) from e


async def get_pull(ctx: ServerContext, ref: PRRef) -> PullRequest:
    try:
        return await ctx.get_pull(ref)
    except GitHubError as e:
        raise github_error(e) from e


@dataclass
class LoadedDiff:
    ref: PRRef
    pull: PullRequest
    path: Path
    head_sha: str
    parsed: ParsedDiff


async def load_pr_diff(ctx: ServerContext, pr_url: str) -> LoadedDiff:
    """Parse the diff of a PR that has already been fetched into the local clone."""
    ref = pr(pr_url)
    if ctx.remote is not None and ref.slug == ctx.remote.slug and ref.number == ctx.remote.number:
        pull = await get_pull(ctx, ref)
        try:
            diff_text = await ctx.remote_repo().diff_text()
        except GitHubError as e:
            raise github_error(e) from e
        globs = ctx.ws.store.get_settings().diff_exclude_globs
        path = ctx.ws.project_path(ref.slug)  # not used for reading in remote mode
        return LoadedDiff(ref, pull, path, ctx.remote.head_sha, parse_diff(diff_text, globs))
    path = ctx.project_dir(ref.slug)
    head_sha = await in_thread(ctx.ws.git.ref_sha, path, pr_ref(ref.number))
    if head_sha is None:
        hint = "call checkout_pr first" if ctx.profile == "addon" else "it should have been fetched"
        raise ToolError(f"PR #{ref.number} is not fetched in {ref.slug}; {hint}.")
    pull = await get_pull(ctx, ref)
    diff_text = await in_thread(ctx.ws.git.local_pr_diff, path, pull.base_ref, ref.number)
    globs = ctx.ws.store.get_settings().diff_exclude_globs
    return LoadedDiff(ref, pull, path, head_sha, parse_diff(diff_text, globs))


async def remote_call[T](coro_fn: Callable[[], Awaitable[T]]) -> T:
    """Run a RemoteRepo call, translating expected errors for the model."""
    try:
        return await coro_fn()
    except GitHubError as e:
        raise github_error(e) from e
    except PathOutsideRepoError as e:
        raise ToolError(str(e)) from e
    except FileNotFoundError as e:
        raise ToolError(f"File not found: {e.args[0] if e.args else e}") from e
    except PermissionError as e:
        raise ToolError(str(e)) from e
