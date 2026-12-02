"""Issue comment drafts: start a run, history, read, edit, publish, regenerate."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.deps import RunnerFactory, get_runner_factory, get_runs, get_workspace
from app.api.reviews import StartIn, StartOut
from app.core.accounts import require_token
from app.core.drafts import (
    DraftLockedError,
    load_issue_comment_draft,
    update_issue_comment_draft,
)
from app.core.models import IssueCommentDocument, IssueCommentEntry, ItemStatus
from app.core.publishing import publish_issue_comment
from app.core.url_parser import parse_issue_url
from app.core.workspace import Workspace
from app.runs.manager import RunManager
from app.workflows.issue_workflow import run_issue

router = APIRouter(prefix="/api/issues", tags=["issues"])


class IssueDetail(BaseModel):
    entry: IssueCommentEntry
    document: IssueCommentDocument


class IssuePatch(BaseModel):
    body: str


class PublishOut(BaseModel):
    url: str
    comment_id: int


def start_issue_run(
    ws: Workspace,
    runs: RunManager,
    runner_factory: RunnerFactory,
    url: str,
    account: str | None,
    instructions: str | None,
) -> StartOut:
    ref = parse_issue_url(url)

    async def work(run_id, emit):
        return await run_issue(
            ws,
            run_id=run_id,
            issue_url=ref.url,
            account=account,
            emit=emit,
            instructions=instructions,
            runner=runner_factory(ws),
        )

    return StartOut(run_id=runs.start("issue", ref.url, account, work).id)


@router.post("", status_code=202)
async def start(
    body: StartIn,
    ws: Workspace = Depends(get_workspace),
    runs: RunManager = Depends(get_runs),
    runner_factory: RunnerFactory = Depends(get_runner_factory),
) -> StartOut:
    account = body.account or ws.store.read().active_account
    return start_issue_run(ws, runs, runner_factory, body.url, account, body.instructions)


@router.get("")
def history(
    project: str | None = None,
    status: ItemStatus | None = None,
    ws: Workspace = Depends(get_workspace),
) -> list[IssueCommentEntry]:
    items = [
        c
        for c in ws.store.read().issue_comments
        if (project is None or c.project == project) and (status is None or c.status == status)
    ]
    return sorted(items, key=lambda c: c.created_at, reverse=True)


@router.get("/{comment_id}")
def get_issue_comment(comment_id: str, ws: Workspace = Depends(get_workspace)) -> IssueDetail:
    entry, doc, _ = load_issue_comment_draft(ws, comment_id)
    return IssueDetail(entry=entry, document=doc)


@router.put("/{comment_id}")
def edit_issue_comment(
    comment_id: str, body: IssuePatch, ws: Workspace = Depends(get_workspace)
) -> IssueDetail:
    _, doc, _ = load_issue_comment_draft(ws, comment_id)
    if doc.status == "published":
        raise DraftLockedError(comment_id)
    doc = doc.model_copy(update={"body": body.body})
    entry = update_issue_comment_draft(ws, doc)
    return IssueDetail(entry=entry, document=doc)


@router.post("/{comment_id}/publish")
async def publish(comment_id: str, ws: Workspace = Depends(get_workspace)) -> PublishOut:
    _, doc, _ = load_issue_comment_draft(ws, comment_id)
    if doc.status == "published":
        raise DraftLockedError(comment_id)
    account = doc.account or ws.store.read().active_account
    if not account:
        raise HTTPException(400, "No GitHub account to publish with; add one in Settings")
    res = await publish_issue_comment(ws, comment_id, require_token(account))
    return PublishOut(url=res.published.html_url, comment_id=res.published.comment_id)


@router.post("/{comment_id}/regenerate", status_code=202)
async def regenerate(
    comment_id: str,
    body: StartIn | None = None,
    ws: Workspace = Depends(get_workspace),
    runs: RunManager = Depends(get_runs),
    runner_factory: RunnerFactory = Depends(get_runner_factory),
) -> StartOut:
    entry, doc, _ = load_issue_comment_draft(ws, comment_id)
    instructions = body.instructions if body else None
    account = (body.account if body else None) or doc.account or ws.store.read().active_account
    return start_issue_run(ws, runs, runner_factory, entry.issue_url, account, instructions)
