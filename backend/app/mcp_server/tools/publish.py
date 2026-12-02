"""Publish tools: post drafts to GitHub. Registered only in the ``addon`` profile;
agents run by the app can never publish."""

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.core.accounts import resolve_token
from app.core.drafts import DraftLockedError, load_issue_comment_draft, load_review_draft
from app.core.github_client import GitHubError
from app.core.models import ReviewEvent
from app.core.publishing import PublishError, publish_issue_comment, publish_review
from app.core.store import NotFoundError
from app.mcp_server.context import ServerContext
from app.mcp_server.tools.common import PUBLISH, github_error


def register(mcp: MCPServer, ctx: ServerContext) -> None:
    def token_for(draft_account: str | None) -> str:
        """Post as the account that created the draft when its token is available."""
        if draft_account and (token := resolve_token(draft_account).token):
            return token
        return ctx.require_token()

    @mcp.tool(annotations=PUBLISH)
    async def post_review(review_id: str, event: ReviewEvent | None = None) -> dict[str, Any]:
        """Post a saved review draft to GitHub as a single review (summary + inline
        comments). `event` defaults to the draft's suggested event. Only do this when
        the user has explicitly asked to publish."""
        try:
            _, doc, _ = load_review_draft(ctx.ws, review_id)
            res = await publish_review(
                ctx.ws, review_id, event or doc.general.suggested_event, token_for(doc.account)
            )
        except NotFoundError as e:
            raise ToolError(f"No review draft with id {review_id!r}") from e
        except DraftLockedError as e:
            raise ToolError("That review was already published") from e
        except PublishError as e:
            raise ToolError(str(e)) from e
        except GitHubError as e:
            raise github_error(e) from e
        return {
            "url": res.published.html_url,
            "inline_comments": res.published.comment_count,
            "moved_to_body": len(res.moved),
            "stale": res.stale,
        }

    @mcp.tool(annotations=PUBLISH)
    async def post_issue_comment(issue_comment_id: str) -> dict[str, Any]:
        """Post a saved issue comment draft to GitHub. Only do this when the user has
        explicitly asked to publish."""
        try:
            _, doc, _ = load_issue_comment_draft(ctx.ws, issue_comment_id)
            res = await publish_issue_comment(ctx.ws, issue_comment_id, token_for(doc.account))
        except NotFoundError as e:
            raise ToolError(f"No issue comment draft with id {issue_comment_id!r}") from e
        except DraftLockedError as e:
            raise ToolError("That comment was already published") from e
        except PublishError as e:
            raise ToolError(str(e)) from e
        except GitHubError as e:
            raise github_error(e) from e
        return {"url": res.published.html_url}
