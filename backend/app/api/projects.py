"""Cloned repositories: list with disk usage, clean up (git gc), delete."""

import re
import shutil
from datetime import datetime

import anyio.to_thread
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.deps import get_workspace
from app.core.store import NotFoundError
from app.core.workspace import Workspace
from app.workflows.common import git_call, repo_lock

router = APIRouter(prefix="/api/projects", tags=["projects"])

_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*_[A-Za-z0-9._-]+$")


class ProjectInfo(BaseModel):
    slug: str
    owner: str
    repo: str
    default_branch: str | None
    last_synced_at: datetime | None
    cloned: bool  # the clone exists on disk
    size_bytes: int | None
    busy: bool  # a run is using it right now


class GcResult(BaseModel):
    before_bytes: int
    after_bytes: int


def _path(ws: Workspace, slug: str):
    if not _SLUG_RE.match(slug) or slug in (".", ".."):
        raise HTTPException(422, f"Invalid project name {slug!r}")
    path = ws.project_path(slug)
    if path.resolve().parent != ws.projects_dir.resolve():
        raise HTTPException(422, f"Invalid project name {slug!r}")
    return path


def _not_busy(slug: str) -> None:
    if repo_lock(slug).locked():
        raise HTTPException(409, "A run is using this repository right now; try again when it ends")


@router.get("")
async def list_projects(ws: Workspace = Depends(get_workspace)) -> list[ProjectInfo]:
    out = []
    for slug, p in ws.store.read().projects.items():
        path = ws.project_path(slug)
        cloned = (path / ".git").is_dir()
        size = await anyio.to_thread.run_sync(ws.git.disk_usage, path) if cloned else None
        out.append(
            ProjectInfo(
                slug=slug,
                owner=p.owner,
                repo=p.repo,
                default_branch=p.default_branch,
                last_synced_at=p.last_synced_at,
                cloned=cloned,
                size_bytes=size,
                busy=repo_lock(slug).locked(),
            )
        )
    return sorted(out, key=lambda i: i.last_synced_at or datetime.min, reverse=True)


@router.post("/{slug}/gc")
async def clean_up(slug: str, ws: Workspace = Depends(get_workspace)) -> GcResult:
    path = _path(ws, slug)
    if not (path / ".git").is_dir():
        raise NotFoundError(slug)
    _not_busy(slug)
    async with repo_lock(slug):
        before = await anyio.to_thread.run_sync(ws.git.disk_usage, path)
        await git_call(ws.git.gc, path)
        after = await anyio.to_thread.run_sync(ws.git.disk_usage, path)
    return GcResult(before_bytes=before, after_bytes=after)


@router.delete("/{slug}", status_code=204)
async def delete_clone(slug: str, ws: Workspace = Depends(get_workspace)) -> None:
    """Delete the clone from disk. Drafts and history are kept; the next run on this
    repository clones it again."""
    path = _path(ws, slug)
    known = slug in ws.store.read().projects
    if not known and not path.exists():
        raise NotFoundError(slug)
    _not_busy(slug)
    async with repo_lock(slug):
        await anyio.to_thread.run_sync(lambda: shutil.rmtree(path, ignore_errors=True))
        with ws.store.transaction() as data:
            data.projects.pop(slug, None)
