"""Read-only GitHub tools: PR/issue metadata, discussion and contributing guidelines."""

from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from app.core.github_client import Comment, GitHubError
from app.core.linked_issues import MAX_ISSUE_BODY_CHARS, find_linked_issues
from app.mcp_server.context import ServerContext
from app.mcp_server.tools.common import (
    READ_ONLY,
    READ_ONLY_REMOTE,
    get_pull,
    github_error,
    in_thread,
    issue,
    pr,
)

MAX_COMMENT_CHARS = 2_000
MAX_GUIDE_CHARS = 15_000
GUIDELINE_FILES = [
    "CONTRIBUTING.md",
    ".github/CONTRIBUTING.md",
    "docs/CONTRIBUTING.md",
    "CONTRIBUTING.rst",
    "CONTRIBUTING",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/pull_request_template.md",
]
TEMPLATE_DIRS = [".github/ISSUE_TEMPLATE"]


def _comment(c: Comment) -> dict[str, Any]:
    body = c.body if len(c.body) <= MAX_COMMENT_CHARS else c.body[:MAX_COMMENT_CHARS] + " …"
    out: dict[str, Any] = {"kind": c.kind, "author": c.author, "body": body}
    if c.created_at:
        out["created_at"] = c.created_at.isoformat()
    if c.path:
        out["path"], out["line"] = c.path, c.line
    if c.state:
        out["state"] = c.state
    return out


def _read_guidelines(root: Path) -> str:
    parts: list[str] = []
    for rel in GUIDELINE_FILES:
        f = root / rel
        if f.is_file():
            text = f.read_text(encoding="utf-8", errors="replace")[:MAX_GUIDE_CHARS]
            parts.append(f"===== {rel} =====\n{text}")
    for rel in TEMPLATE_DIRS:
        d = root / rel
        if d.is_dir():
            for f in sorted(d.iterdir()):
                if f.is_file() and f.suffix in (".md", ".yml", ".yaml"):
                    text = f.read_text(encoding="utf-8", errors="replace")[:MAX_GUIDE_CHARS]
                    parts.append(f"===== {rel}/{f.name} =====\n{text}")
    return "\n\n".join(parts) or "No contributing guidelines or templates found."


def register(mcp: MCPServer, ctx: ServerContext) -> None:
    @mcp.tool(annotations=READ_ONLY_REMOTE)
    async def get_pr_metadata(pr_url: str) -> dict[str, Any]:
        """Title, description, author, state, base/head branches and head SHA of a PR."""
        pull = await get_pull(ctx, pr(pr_url))
        return pull.model_dump()

    @mcp.tool(annotations=READ_ONLY_REMOTE)
    async def get_pr_existing_comments(pr_url: str) -> list[dict[str, Any]]:
        """Existing reviews, inline review comments and conversation comments on a PR,
        so you don't repeat points that were already made."""
        ref = pr(pr_url)
        try:
            async with ctx.github() as gh:
                reviews = await gh.list_pull_reviews(ref.owner, ref.repo, ref.number)
                inline = await gh.list_pull_review_comments(ref.owner, ref.repo, ref.number)
                convo = await gh.list_issue_comments(ref.owner, ref.repo, ref.number)
        except GitHubError as e:
            raise github_error(e) from e
        reviews = [r for r in reviews if r.body.strip()]
        items = sorted(
            [*reviews, *inline, *convo],
            key=lambda c: c.created_at.timestamp() if c.created_at else 0,
        )
        return [_comment(c) for c in items]

    @mcp.tool(annotations=READ_ONLY_REMOTE)
    async def get_pr_linked_issues(pr_url: str) -> list[dict[str, Any]]:
        """Issues this PR is linked to (closing keywords, sidebar links, issue URLs in
        the description), with title and description, so you can check the change
        against what each issue asks for."""
        ref = pr(pr_url)
        pull = await get_pull(ctx, ref)
        try:
            async with ctx.github() as gh:
                issues = await find_linked_issues(gh, ref.owner, ref.repo, ref.number, pull.body)
        except GitHubError as e:
            raise github_error(e) from e
        return [
            {
                "ref": f"{i.owner}/{i.repo}#{i.number}",
                "title": i.title,
                "state": i.state,
                "url": i.url,
                "body": i.body[:MAX_ISSUE_BODY_CHARS],
            }
            for i in issues
        ]

    @mcp.tool(annotations=READ_ONLY_REMOTE)
    async def get_issue(issue_url: str) -> dict[str, Any]:
        """Title, body, state, labels and assignees of an issue."""
        ref = issue(issue_url)
        try:
            async with ctx.github() as gh:
                data = await gh.get_issue(ref.owner, ref.repo, ref.number)
        except GitHubError as e:
            raise github_error(e) from e
        return data.model_dump()

    @mcp.tool(annotations=READ_ONLY_REMOTE)
    async def get_issue_comments(issue_url: str) -> list[dict[str, Any]]:
        """The discussion thread of an issue, oldest first."""
        ref = issue(issue_url)
        try:
            async with ctx.github() as gh:
                comments = await gh.list_issue_comments(ref.owner, ref.repo, ref.number)
        except GitHubError as e:
            raise github_error(e) from e
        return [_comment(c) for c in comments]

    @mcp.tool(annotations=READ_ONLY)
    async def get_contributing_guidelines(project: str) -> str:
        """CONTRIBUTING files plus issue and pull request templates of a cloned project.
        Follow any conventions they set (required phrasing, bots, ETA, claiming rules)."""
        return await in_thread(_read_guidelines, ctx.project_dir(project))
