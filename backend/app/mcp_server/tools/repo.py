"""Repository tools: clone/checkout (addon profile) and read-only inspection."""

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.core.models import Project
from app.core.utils import utc_now
from app.mcp_server.context import ServerContext
from app.mcp_server.tools.common import (
    LOCAL_WRITE,
    READ_ONLY,
    in_thread,
    load_pr_diff,
    pr,
    remote_call,
    repo,
)

DIFF_LEGEND = (
    "Annotated diff. Columns: old line number (LEFT side), new line number (RIGHT side), "
    "then the line with its marker (+ added, - removed, space = context).\n"
    "To comment on an added or context line use side=RIGHT with the new line number; "
    "on a removed line use side=LEFT with the old line number.\n\n"
)


def register(mcp: MCPServer, ctx: ServerContext) -> None:
    git = ctx.ws.git

    def record_project(owner: str, name: str, default_branch: str) -> str:
        slug = f"{owner}_{name}"
        ctx.ws.store.upsert_project(
            slug,
            Project(
                owner=owner,
                repo=name,
                path=ctx.ws.rel(ctx.ws.project_path(slug)),
                default_branch=default_branch,
                last_synced_at=utc_now(),
            ),
        )
        return slug

    # ── clone / checkout: addon profile only (the app prepares repos itself) ──

    if ctx.profile == "addon":

        @mcp.tool(annotations=LOCAL_WRITE)
        async def clone_or_sync_repo(repo_url: str) -> dict[str, Any]:
            """Clone a GitHub repository into the local projects folder, or fetch the
            latest changes if it is already cloned. Accepts a repo, PR or issue URL.
            Returns the project name ("{owner}_{repo}") used by the other tools."""
            ref = repo(repo_url)
            res = await in_thread(git.clone_or_sync, ref.owner, ref.repo, ctx.token)
            slug = record_project(ref.owner, ref.repo, res.default_branch)
            return {"project": slug, "cloned": res.cloned, "default_branch": res.default_branch}

        @mcp.tool(annotations=LOCAL_WRITE)
        async def checkout_pr(pr_url: str) -> dict[str, Any]:
            """Clone/sync the repository and check out the pull request's head commit.
            Local changes in the clone are discarded."""
            ref = pr(pr_url)
            res = await in_thread(git.clone_or_sync, ref.owner, ref.repo, ctx.token)
            record_project(ref.owner, ref.repo, res.default_branch)
            sha = await in_thread(git.checkout_pr, res.path, ref.number, ctx.token)
            return {"project": ref.slug, "branch": f"pr/{ref.number}", "head_sha": sha}

        @mcp.tool(annotations=LOCAL_WRITE)
        async def checkout_default_branch(project: str) -> dict[str, Any]:
            """Check out the latest default branch of a cloned project (e.g. before
            studying the code for an issue). Local changes are discarded."""
            path = ctx.project_dir(project)
            branch = await in_thread(git.checkout_default_branch, path, ctx.token)
            return {"project": project, "branch": branch, "head_sha": git.head_sha(path)}

    # ── read-only ──────────────────────────────────────────────────────────────

    @mcp.tool(annotations=READ_ONLY)
    async def list_changed_files(pr_url: str) -> dict[str, Any]:
        """List the files changed by a pull request with status and +/- line counts.
        Files marked excluded (lockfiles, build output) are usually not worth reviewing."""
        d = await load_pr_diff(ctx, pr_url)
        return {
            "project": d.ref.slug,
            "base": d.pull.base_ref,
            "head_sha": d.head_sha,
            "annotated_diff_chars": d.parsed.annotated_size(),
            "files": [
                {
                    "path": f.path,
                    "status": f.status,
                    "old_path": f.old_path,
                    "additions": f.additions,
                    "deletions": f.deletions,
                    "binary": f.is_binary,
                    "excluded": f.excluded,
                }
                for f in d.parsed.files
            ],
        }

    @mcp.tool(annotations=READ_ONLY)
    async def get_pr_diff(
        pr_url: str, path: str | None = None, include_excluded: bool = False
    ) -> str:
        """Get the pull request diff with old/new line numbers on every line, which you
        need to anchor inline review comments. Pass `path` to get a single file. For a
        large PR, the whole diff may be replaced by a file list; then request each file."""
        d = await load_pr_diff(ctx, pr_url)
        max_chars = ctx.ws.store.get_settings().review_max_diff_chars
        if path is not None:
            f = d.parsed.get(path)
            if f is None:
                raise ToolError(f"{path!r} is not changed in this PR; see list_changed_files")
            text = f.annotated
            if len(text) > max_chars:
                text = text[:max_chars] + f"\n… truncated ({len(f.annotated)} chars total)\n"
            return DIFF_LEGEND + text

        text = d.parsed.annotated(include_excluded=include_excluded)
        if len(text) <= max_chars:
            return DIFF_LEGEND + (text or "(empty diff)")
        sizes = "\n".join(
            f"- {f.path} ({f.status}, +{f.additions} -{f.deletions}, {len(f.annotated)} chars)"
            for f in d.parsed.files
            if include_excluded or not f.excluded
        )
        return (
            f"The full diff is too large ({len(text)} chars > {max_chars}). "
            f"Call get_pr_diff with `path` for each file you want to review:\n{sizes}\n"
        )

    @mcp.tool(annotations=READ_ONLY)
    async def read_file(
        project: str, path: str, start_line: int | None = None, end_line: int | None = None
    ) -> str:
        """Read a file from the project's current checkout, with line numbers.
        Use start_line/end_line for large files."""
        if ctx.is_remote(project):
            repo = ctx.remote_repo()
            sl = await remote_call(lambda: repo.read_file(path, start_line, end_line))
        else:
            sl = await in_thread(
                git.read_file, ctx.project_dir(project), path, start_line, end_line
            )
        width = len(str(max(sl.end_line, 1)))
        body = "\n".join(
            f"{n:>{width}} | {line}"
            for n, line in enumerate(sl.content.split("\n"), start=sl.start_line)
        )
        note = f"\n… truncated; continue with start_line={sl.end_line + 1}" if sl.truncated else ""
        return f"{path} (lines {sl.start_line}-{sl.end_line} of {sl.total_lines})\n{body}{note}"

    @mcp.tool(annotations=READ_ONLY)
    async def list_files(project: str, path: str = ".", depth: int = 2) -> list[str]:
        """List tracked files under `path`. Directories deeper than `depth` are
        collapsed into a trailing-slash entry."""
        if ctx.is_remote(project):
            repo = ctx.remote_repo()
            return await remote_call(lambda: repo.list_files(path, max(1, depth)))
        return await in_thread(git.ls_files, ctx.project_dir(project), path, max(1, depth))

    @mcp.tool(annotations=READ_ONLY)
    async def search_code(
        project: str, pattern: str, glob: str | None = None, max_results: int = 50
    ) -> list[dict[str, Any]]:
        """Search tracked files with `git grep` using a POSIX extended regex
        (no \\w or \\d: use [A-Za-z0-9_] and [0-9]). Optionally limit to a glob like
        'src/**/*.py'. In an API-only review there is no local copy: the search uses
        GitHub code search instead, which matches literal text only, covers the default
        branch (not the PR's changes) and ignores `glob`."""
        if ctx.is_remote(project):
            repo = ctx.remote_repo()
            return await remote_call(lambda: repo.search(pattern, min(max_results, 100)))
        matches = await in_thread(
            git.grep, ctx.project_dir(project), pattern, glob, min(max_results, 200)
        )
        return [{"path": m.path, "line": m.line, "text": m.text[:300]} for m in matches]

    @mcp.tool(annotations=READ_ONLY)
    async def git_log(project: str, path: str | None = None, limit: int = 20) -> list[dict]:
        """Recent commits of the current checkout, optionally for one file."""
        if ctx.is_remote(project):
            repo = ctx.remote_repo()
            entries = await remote_call(lambda: repo.log(path, min(limit, 100)))
        else:
            entries = await in_thread(git.log, ctx.project_dir(project), path, min(limit, 100))
        return [e.__dict__ for e in entries]
