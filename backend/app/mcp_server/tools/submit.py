"""Submit tools: how an agent hands its result back. They save drafts; they never
post to GitHub."""

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from app.core.drafts import save_issue_comment_draft, save_review_draft
from app.core.github_client import GitHubError
from app.core.models import (
    FileReview,
    GeneralReview,
    InlineComment,
    IssueCommentDocument,
    IssuePrechecks,
    PRInfo,
    ReviewDocument,
    ReviewEvent,
    Severity,
    Side,
    UnanchoredComment,
)
from app.core.utils import new_id
from app.mcp_server.context import ServerContext
from app.mcp_server.tools.common import SAVE_DRAFT, github_error, issue, load_pr_diff

SAVED_NOTE = "Saved as a draft. The user will review, edit and publish it; you are done."


class SubmittedComment(BaseModel):
    line: int = Field(description="Line number from the annotated diff (new number for RIGHT)")
    side: Side = Field("RIGHT", description="RIGHT: added/context line; LEFT: removed line")
    start_line: int | None = Field(None, description="First line of a multi-line range")
    start_side: Side | None = None
    severity: Severity
    body: str = Field(description="Markdown. May contain a ```suggestion block")


class SubmittedFile(BaseModel):
    path: str
    summary: str = Field("", description="One or two sentences on this file's changes")
    comments: list[SubmittedComment] = Field(default_factory=list)


def register(mcp: MCPServer, ctx: ServerContext) -> None:
    @mcp.tool(annotations=SAVE_DRAFT)
    async def submit_review(
        pr_url: str,
        general_summary: str,
        suggested_event: ReviewEvent,
        files: list[SubmittedFile],
        move_invalid_to_general: bool = False,
    ) -> dict[str, Any]:
        """Submit your finished review of the pull request as a draft.

        general_summary: markdown overview (what the PR does, assessment, main risks).
        files: per-file summary and inline comments anchored to lines of the annotated
        diff from get_pr_diff. Every anchor is validated; if any is invalid nothing is
        saved and you get the list of problems with the nearest valid lines, so fix them
        and call again. If a comment can't be anchored, set move_invalid_to_general=true
        to put such comments into the general review instead.
        """
        if not general_summary.strip():
            raise ToolError("general_summary must not be empty")
        d = await load_pr_diff(ctx, pr_url)

        errors: list[str] = []
        moved: list[UnanchoredComment] = []
        reviews: list[FileReview] = []
        for fi, f in enumerate(files):
            kept: list[InlineComment] = []
            for ci, c in enumerate(f.comments):
                if c.start_line == c.line and c.start_side in (None, c.side):
                    c = c.model_copy(update={"start_line": None, "start_side": None})
                reason = d.parsed.validate_anchor(
                    f.path, c.line, c.side, c.start_line, c.start_side
                )
                if reason is None:
                    kept.append(
                        InlineComment(id=f"c{len(kept) + 1}", **c.model_dump(), included=True)
                    )
                    continue
                if move_invalid_to_general:
                    moved.append(
                        UnanchoredComment(path=f.path, line=c.line, body=c.body, reason=reason)
                    )
                    continue
                near = d.parsed.nearest_lines(f.path, c.line, c.side)
                hint = f" Nearest valid {c.side} lines: {near}." if near else ""
                errors.append(f"files[{fi}].comments[{ci}] ({f.path}:{c.line}): {reason}.{hint}")
            if d.parsed.get(f.path) is None and not f.comments:
                errors.append(f"files[{fi}]: {f.path!r} is not changed in this PR")
            reviews.append(FileReview(path=f.path, summary=f.summary, comments=kept))

        if errors:
            raise ToolError(
                "Nothing was saved. Fix these anchors and call submit_review again "
                "(or set move_invalid_to_general=true):\n- " + "\n- ".join(errors)
            )

        # renumber comment ids across the whole review so they are unique
        n = 0
        for fr in reviews:
            for c in fr.comments:
                n += 1
                c.id = f"c{n}"

        pull = d.pull
        doc = ReviewDocument(
            id=new_id("r"),
            run_id=ctx.run_id,
            pr=PRInfo(
                owner=d.ref.owner,
                repo=d.ref.repo,
                number=d.ref.number,
                url=d.ref.url,
                title=pull.title,
                author=pull.author,
                base_ref=pull.base_ref,
                head_ref=pull.head_ref,
                head_sha=d.head_sha,
                state="merged" if pull.merged else pull.state,
            ),
            account=ctx.account,
            agent=ctx.agent_info(),
            general=GeneralReview(summary=general_summary, suggested_event=suggested_event),
            files=[fr for fr in reviews if fr.comments or fr.summary.strip()],
            unanchored=moved,
        )
        entry = save_review_draft(ctx.ws, doc)
        return {
            "review_id": entry.id,
            "file": entry.file,
            "inline_comments": n,
            "moved_to_general": len(moved),
            "note": SAVED_NOTE,
        }

    @mcp.tool(annotations=SAVE_DRAFT)
    async def submit_issue_comment(
        issue_url: str, body: str, warnings: list[str] | None = None
    ) -> dict[str, Any]:
        """Submit the issue comment you wrote (markdown) as a draft. Put anything the
        user should know before posting (e.g. someone else already asked to be assigned)
        in `warnings`; it is shown to the user, not posted."""
        if not body.strip():
            raise ToolError("body must not be empty")
        ref = issue(issue_url)
        try:
            async with ctx.github() as gh:
                data = await gh.get_issue(ref.owner, ref.repo, ref.number)
        except GitHubError as e:
            raise github_error(e) from e

        doc = IssueCommentDocument(
            id=new_id("i"),
            run_id=ctx.run_id,
            issue_url=ref.url,
            issue_number=ref.number,
            issue_title=data.title,
            account=ctx.account,
            agent=ctx.agent,
            prechecks=IssuePrechecks(
                state="closed" if data.state == "closed" else "open",
                assignees=data.assignees,
                warnings=list(warnings or []),
            ),
            body=body.strip(),
        )
        entry = save_issue_comment_draft(ctx.ws, doc, ref.owner, ref.repo)
        return {"issue_comment_id": entry.id, "file": entry.file, "note": SAVED_NOTE}
