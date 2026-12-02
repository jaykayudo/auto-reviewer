"""Post drafts to GitHub (plan §9).

A review goes out as **one** ``POST /pulls/{n}/reviews`` request: the general
summary is the body and the included inline comments ride along in
``comments[]``. Any comment whose anchor isn't in the diff would make GitHub
reject the whole request (422), so such comments are moved into the body
instead of being sent inline.
"""

from dataclasses import dataclass, field

from app.core.diff_parser import ParsedDiff, parse_diff
from app.core.drafts import (
    DraftLockedError,
    load_issue_comment_draft,
    load_review_draft,
    update_issue_comment_draft,
    update_review_draft,
)
from app.core.git_service import GitError
from app.core.github_client import GitHubClient
from app.core.models import (
    PublishedComment,
    PublishedReview,
    ReviewDocument,
    ReviewEvent,
    UnanchoredComment,
)
from app.core.url_parser import parse_issue_url, project_slug
from app.core.workspace import Workspace


class PublishError(Exception):
    pass


@dataclass
class ReviewPayload:
    event: ReviewEvent
    body: str
    comments: list[dict] = field(default_factory=list)
    moved: list[UnanchoredComment] = field(default_factory=list)


@dataclass
class PublishResult:
    published: PublishedReview | PublishedComment
    stale: bool = False  # PR head moved since the review was generated
    moved: list[UnanchoredComment] = field(default_factory=list)


def _comment_body(severity: str, body: str) -> str:
    return f"**[{severity}]** {body.strip()}"


def _format_location(c: UnanchoredComment) -> str:
    return f"`{c.path}:{c.line}`" if c.line else f"`{c.path}`"


def build_review_payload(
    doc: ReviewDocument, event: ReviewEvent, parsed: ParsedDiff | None = None
) -> ReviewPayload:
    """Turn a review document into the GitHub request body.

    ``parsed`` is the diff to re-validate anchors against; when None, anchors are
    trusted (they were validated at submit time).
    """
    payload = ReviewPayload(event=event, body="")
    for f in doc.files:
        for c in f.comments:
            if not c.included:
                continue
            reason = (
                parsed.validate_anchor(f.path, c.line, c.side, c.start_line, c.start_side)
                if parsed
                else None
            )
            if reason:
                payload.moved.append(
                    UnanchoredComment(
                        path=f.path,
                        line=c.line,
                        body=_comment_body(c.severity, c.body),
                        reason=reason,
                    )
                )
                continue
            item: dict = {
                "path": f.path,
                "line": c.line,
                "side": c.side,
                "body": _comment_body(c.severity, c.body),
            }
            if c.start_line is not None:
                item["start_line"] = c.start_line
                item["start_side"] = c.start_side or c.side
            payload.comments.append(item)

    sections = [doc.general.summary.strip()]
    file_notes = [f"- **`{f.path}`**: {f.summary.strip()}" for f in doc.files if f.summary.strip()]
    if file_notes:
        sections.append("### File notes\n" + "\n".join(file_notes))
    outside = [*doc.unanchored, *payload.moved]
    if outside:
        lines = [f"- {_format_location(c)}: {c.body.strip()}" for c in outside]
        sections.append("### Comments on lines outside the diff\n" + "\n".join(lines))
    payload.body = "\n\n".join(s for s in sections if s)

    if event in ("APPROVE", "REQUEST_CHANGES") and not doc.general.summary.strip():
        raise PublishError(f"{event} needs a non-empty general review")
    if not payload.body and not payload.comments:
        raise PublishError("Nothing to post: the review is empty")
    return payload


def check_event_allowed(event: ReviewEvent, pr_author: str | None, login: str) -> None:
    if event != "COMMENT" and pr_author and pr_author.lower() == login.lower():
        raise PublishError(f"GitHub doesn't allow {event} on your own pull request")


async def publish_review(
    ws: Workspace, review_id: str, event: ReviewEvent, token: str
) -> PublishResult:
    _, doc, _ = load_review_draft(ws, review_id)
    if doc.status == "published":
        raise DraftLockedError(review_id)
    pr = doc.pr

    async with GitHubClient(token) as gh:
        login = await gh.get_authenticated_user()
        current = await gh.get_pull(pr.owner, pr.repo, pr.number)
        check_event_allowed(event, current.author, login)

        # Re-validate against the reviewed commit's diff when the clone has it.
        parsed = None
        path = ws.project_path(project_slug(pr.owner, pr.repo))
        if (path / ".git").is_dir():
            try:
                parsed = parse_diff(ws.git.local_pr_diff(path, pr.base_ref, pr.number))
            except GitError:
                parsed = None  # refs missing locally; anchors were validated at submit

        payload = build_review_payload(doc, event, parsed)
        res = await gh.create_review(
            pr.owner,
            pr.repo,
            pr.number,
            commit_id=pr.head_sha,
            event=payload.event,
            body=payload.body,
            comments=payload.comments,
        )

    published = PublishedReview(
        review_id=res["id"],
        html_url=res.get("html_url") or pr.url,
        event=event,
        comment_count=len(payload.comments),
    )
    doc = doc.model_copy(update={"status": "published", "published": published})
    update_review_draft(ws, doc)
    return PublishResult(published, stale=current.head_sha != pr.head_sha, moved=payload.moved)


async def publish_issue_comment(ws: Workspace, comment_id: str, token: str) -> PublishResult:
    _, doc, _ = load_issue_comment_draft(ws, comment_id)
    if doc.status == "published":
        raise DraftLockedError(comment_id)
    if not doc.body.strip():
        raise PublishError("Nothing to post: the comment is empty")
    ref = parse_issue_url(doc.issue_url)

    async with GitHubClient(token) as gh:
        res = await gh.create_issue_comment(ref.owner, ref.repo, ref.number, doc.body)

    published = PublishedComment(comment_id=res["id"], html_url=res.get("html_url") or ref.url)
    doc = doc.model_copy(update={"status": "published", "published": published})
    update_issue_comment_draft(ws, doc)
    return PublishResult(published)
