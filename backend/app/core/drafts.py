"""Create, load and update review / issue-comment drafts.

A draft is two things kept in sync: the document file (``reviews/…json`` or
``issues/…md``) and its history entry in ``data.json``. Everything that writes
drafts (MCP submit tools, the HTTP API, publishing) goes through here.
"""

from pathlib import Path

from app.core.issue_files import issue_file_path, load_issue_comment, save_issue_comment
from app.core.models import (
    IssueCommentDocument,
    IssueCommentEntry,
    ReviewDocument,
    ReviewEntry,
)
from app.core.review_files import load_review, review_file_path, save_review
from app.core.url_parser import project_slug
from app.core.workspace import Workspace


class DraftLockedError(Exception):
    """The draft was already published and can no longer change."""


def _agent_label(doc: ReviewDocument) -> str | None:
    if doc.agent is None:
        return None
    parts = [doc.agent.mode, doc.agent.name] + ([doc.agent.model] if doc.agent.model else [])
    return ":".join(parts)


# ── reviews ────────────────────────────────────────────────────────────────────


def save_review_draft(ws: Workspace, doc: ReviewDocument) -> ReviewEntry:
    """Write a review document and record it in data.json.

    If a draft from the same run already exists, it is replaced (same id and file),
    so an agent that submits twice doesn't leave two drafts behind.
    """
    project = project_slug(doc.pr.owner, doc.pr.repo)
    existing = ws.store.find_review_by_run(doc.run_id) if doc.run_id else None
    if existing:
        doc = doc.model_copy(update={"id": existing.id, "created_at": existing.created_at})
        path = ws.abs(existing.file)
    else:
        path = review_file_path(ws.reviews_dir, project, doc.pr.number, doc.created_at)
    save_review(path, doc)

    entry = ReviewEntry(
        id=doc.id,
        run_id=doc.run_id,
        project=project,
        file=ws.rel(path),
        account=doc.account,
        agent=_agent_label(doc),
        status=doc.status,
        created_at=doc.created_at,
        pr_number=doc.pr.number,
        pr_url=doc.pr.url,
        pr_title=doc.pr.title,
    )
    if existing:
        ws.store.update_review(existing.id, **entry.model_dump())
    else:
        ws.store.add_review(entry)
    return entry


def load_review_draft(ws: Workspace, review_id: str) -> tuple[ReviewEntry, ReviewDocument, Path]:
    entry = ws.store.get_review(review_id)
    path = ws.abs(entry.file)
    return entry, load_review(path), path


def update_review_draft(
    ws: Workspace, doc: ReviewDocument, *, allow_published: bool = False
) -> ReviewEntry:
    """Persist an edited document; the data.json entry follows its status."""
    entry, current, path = load_review_draft(ws, doc.id)
    if current.status == "published" and not allow_published:
        raise DraftLockedError(doc.id)
    save_review(path, doc)
    return ws.store.update_review(
        doc.id,
        status=doc.status,
        published_at=doc.published.published_at if doc.published else None,
        github_url=doc.published.html_url if doc.published else None,
    )


# ── issue comments ─────────────────────────────────────────────────────────────


def save_issue_comment_draft(
    ws: Workspace, doc: IssueCommentDocument, owner: str, repo: str
) -> IssueCommentEntry:
    project = project_slug(owner, repo)
    existing = ws.store.find_issue_comment_by_run(doc.run_id) if doc.run_id else None
    if existing:
        doc = doc.model_copy(update={"id": existing.id, "created_at": existing.created_at})
        path = ws.abs(existing.file)
    else:
        path = issue_file_path(ws.issues_dir, project, doc.issue_number, doc.created_at)
    save_issue_comment(path, doc)

    entry = IssueCommentEntry(
        id=doc.id,
        run_id=doc.run_id,
        project=project,
        file=ws.rel(path),
        account=doc.account,
        agent=doc.agent,
        status=doc.status,
        created_at=doc.created_at,
        issue_number=doc.issue_number,
        issue_url=doc.issue_url,
        issue_title=doc.issue_title,
    )
    if existing:
        ws.store.update_issue_comment(existing.id, **entry.model_dump())
    else:
        ws.store.add_issue_comment(entry)
    return entry


def load_issue_comment_draft(
    ws: Workspace, comment_id: str
) -> tuple[IssueCommentEntry, IssueCommentDocument, Path]:
    entry = ws.store.get_issue_comment(comment_id)
    path = ws.abs(entry.file)
    return entry, load_issue_comment(path), path


def update_issue_comment_draft(
    ws: Workspace, doc: IssueCommentDocument, *, allow_published: bool = False
) -> IssueCommentEntry:
    entry, current, path = load_issue_comment_draft(ws, doc.id)
    if current.status == "published" and not allow_published:
        raise DraftLockedError(doc.id)
    save_issue_comment(path, doc)
    return ws.store.update_issue_comment(
        doc.id,
        status=doc.status,
        published_at=doc.published.published_at if doc.published else None,
        github_url=doc.published.html_url if doc.published else None,
    )


def discard_run_drafts(ws: Workspace, run_id: str) -> list[str]:
    """Delete every draft a run produced (files and data.json entries)."""
    removed: list[str] = []
    with ws.store.transaction() as data:
        for items in (data.reviews, data.issue_comments):
            for entry in [e for e in items if e.run_id == run_id]:
                ws.abs(entry.file).unlink(missing_ok=True)
                items.remove(entry)
                removed.append(entry.id)
    return removed
