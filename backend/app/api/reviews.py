"""Review drafts: start a run, history, read, edit, publish, regenerate."""

import anyio.to_thread
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.deps import RunnerFactory, get_runner_factory, get_runs, get_workspace
from app.core.accounts import require_token, resolve_token
from app.core.diff_parser import parse_diff
from app.core.drafts import DraftLockedError, load_review_draft, update_review_draft
from app.core.git_service import GitError
from app.core.github_client import GitHubError
from app.core.models import ItemStatus, ReviewDocument, ReviewEntry, ReviewEvent, Severity
from app.core.publishing import PublishResult, publish_review
from app.core.remote_repo import RemoteRepo, RemoteTarget
from app.core.url_parser import parse_pr_url, project_slug
from app.core.workspace import Workspace
from app.runs.manager import RunManager
from app.workflows.review_workflow import run_review

router = APIRouter(prefix="/api/reviews", tags=["reviews"])


class StartIn(BaseModel):
    url: str
    instructions: str | None = None
    account: str | None = None  # default: the active account
    api_only: bool = False  # reviews only: read through the GitHub API, no clone


class StartOut(BaseModel):
    run_id: str


class ReviewDetail(BaseModel):
    entry: ReviewEntry
    document: ReviewDocument


class CommentPatch(BaseModel):
    id: str
    body: str | None = None
    included: bool | None = None
    severity: Severity | None = None


class FilePatch(BaseModel):
    path: str
    summary: str | None = None
    comments: list[CommentPatch] = []


class ReviewPatch(BaseModel):
    """Editable parts only: texts, severities and include flags. Anchors (paths and
    lines) can't change, so an edit can't introduce an invalid one."""

    general_summary: str | None = None
    suggested_event: ReviewEvent | None = None
    files: list[FilePatch] = []


class SnippetLine(BaseModel):
    kind: str  # "+", "-" or " "
    old: int | None
    new: int | None
    text: str


class Snippets(BaseModel):
    available: bool  # false when the clone or the reviewed commit is gone
    snippets: dict[str, list[SnippetLine]]  # comment id -> lines


class PublishIn(BaseModel):
    event: ReviewEvent | None = None  # default: the draft's suggested event


class PublishOut(BaseModel):
    url: str
    review_id: int
    event: ReviewEvent
    inline_comments: int
    moved_to_body: int
    stale: bool


def start_review_run(
    ws: Workspace,
    runs: RunManager,
    runner_factory: RunnerFactory,
    url: str,
    account: str | None,
    instructions: str | None,
    api_only: bool = False,
) -> StartOut:
    ref = parse_pr_url(url)  # 422 before anything starts

    async def work(run_id, emit):
        return await run_review(
            ws,
            run_id=run_id,
            pr_url=ref.url,
            account=account,
            emit=emit,
            instructions=instructions,
            runner=runner_factory(ws),
            api_only=api_only,
        )

    return StartOut(run_id=runs.start("review", ref.url, account, work).id)


@router.post("", status_code=202)
async def start(
    body: StartIn,
    ws: Workspace = Depends(get_workspace),
    runs: RunManager = Depends(get_runs),
    runner_factory: RunnerFactory = Depends(get_runner_factory),
) -> StartOut:
    account = body.account or ws.store.read().active_account
    return start_review_run(
        ws, runs, runner_factory, body.url, account, body.instructions, body.api_only
    )


@router.get("")
def history(
    project: str | None = None,
    status: ItemStatus | None = None,
    ws: Workspace = Depends(get_workspace),
) -> list[ReviewEntry]:
    items = [
        r
        for r in ws.store.read().reviews
        if (project is None or r.project == project) and (status is None or r.status == status)
    ]
    return sorted(items, key=lambda r: r.created_at, reverse=True)


@router.get("/{review_id}")
def get_review(review_id: str, ws: Workspace = Depends(get_workspace)) -> ReviewDetail:
    entry, doc, _ = load_review_draft(ws, review_id)
    return ReviewDetail(entry=entry, document=doc)


@router.get("/{review_id}/snippets")
async def snippets(review_id: str, ws: Workspace = Depends(get_workspace)) -> Snippets:
    """The diff lines around each inline comment, from the exact commit that was
    reviewed. Computed locally from the clone (no network)."""
    _, doc, _ = load_review_draft(ws, review_id)
    pr = doc.pr
    path = ws.project_path(project_slug(pr.owner, pr.repo))
    text: str | None = None
    if (path / ".git").is_dir():
        try:
            text = await anyio.to_thread.run_sync(
                ws.git.diff, path, f"origin/{pr.base_ref}", pr.head_sha
            )
        except GitError:
            text = None
    if text is None:
        # no clone (API-only review, or deleted): the same diff from GitHub
        account = doc.account or ws.store.read().active_account
        target = RemoteTarget(pr.owner, pr.repo, pr.number, pr.head_sha, pr.base_ref)
        try:
            text = await RemoteRepo(
                target, resolve_token(account).token if account else None
            ).diff_text()
        except GitHubError:
            return Snippets(available=False, snippets={})
    parsed = parse_diff(text)
    out: dict[str, list[SnippetLine]] = {}
    for f in doc.files:
        fd = parsed.get(f.path)
        if fd is None:
            continue
        for c in f.comments:
            lines = fd.snippet(c.line, c.side, c.start_line, c.start_side)
            out[c.id] = [
                SnippetLine(kind=dl.kind, old=dl.old, new=dl.new, text=dl.text) for dl in lines
            ]
    return Snippets(available=True, snippets=out)


@router.put("/{review_id}")
def edit_review(
    review_id: str, body: ReviewPatch, ws: Workspace = Depends(get_workspace)
) -> ReviewDetail:
    _, doc, _ = load_review_draft(ws, review_id)
    if doc.status == "published":
        raise DraftLockedError(review_id)
    doc = doc.model_copy(deep=True)
    if body.general_summary is not None:
        doc.general.summary = body.general_summary
    if body.suggested_event is not None:
        doc.general.suggested_event = body.suggested_event
    files = {f.path: f for f in doc.files}
    for fp in body.files:
        target = files.get(fp.path)
        if target is None:
            raise HTTPException(422, f"No file {fp.path!r} in this review")
        if fp.summary is not None:
            target.summary = fp.summary
        comments = {c.id: c for c in target.comments}
        for cp in fp.comments:
            comment = comments.get(cp.id)
            if comment is None:
                raise HTTPException(422, f"No comment {cp.id!r} on {fp.path!r}")
            for field in ("body", "included", "severity"):
                if (value := getattr(cp, field)) is not None:
                    setattr(comment, field, value)
    entry = update_review_draft(ws, doc)
    return ReviewDetail(entry=entry, document=doc)


@router.post("/{review_id}/publish")
async def publish(
    review_id: str, body: PublishIn, ws: Workspace = Depends(get_workspace)
) -> PublishOut:
    _, doc, _ = load_review_draft(ws, review_id)
    if doc.status == "published":
        raise DraftLockedError(review_id)
    account = doc.account or ws.store.read().active_account
    if not account:
        raise HTTPException(400, "No GitHub account to publish with; add one in Settings")
    event = body.event or doc.general.suggested_event
    res: PublishResult = await publish_review(ws, review_id, event, require_token(account))
    return PublishOut(
        url=res.published.html_url,
        review_id=res.published.review_id,
        event=event,
        inline_comments=res.published.comment_count,
        moved_to_body=len(res.moved),
        stale=res.stale,
    )


@router.post("/{review_id}/regenerate", status_code=202)
async def regenerate(
    review_id: str,
    body: StartIn | None = None,
    ws: Workspace = Depends(get_workspace),
    runs: RunManager = Depends(get_runs),
    runner_factory: RunnerFactory = Depends(get_runner_factory),
) -> StartOut:
    """Run the agent again for the same PR; creates a new draft."""
    entry, doc, _ = load_review_draft(ws, review_id)
    instructions = body.instructions if body else None
    api_only = body.api_only if body else False
    account = (body.account if body else None) or doc.account or ws.store.read().active_account
    return start_review_run(ws, runs, runner_factory, entry.pr_url, account, instructions, api_only)
