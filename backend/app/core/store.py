"""``data.json``: the app's small JSON database.

The backend and the MCP server (a separate process) both write this file, so
every read-modify-write runs under a cross-process file lock, and writes are
atomic (temp file + ``os.replace``) so readers never see a partial file.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

from filelock import FileLock

from app.config import get_settings
from app.core.models import (
    AppData,
    AppSettings,
    IssueCommentEntry,
    Project,
    ReviewEntry,
)
from app.core.utils import atomic_write_text


class NotFoundError(KeyError):
    pass


class Store:
    def __init__(self, path: Path, lock_timeout: float = 10.0) -> None:
        self.path = path
        self._lock = FileLock(str(path) + ".lock", timeout=lock_timeout)

    # ── low level ──────────────────────────────────────────────────────────────

    def _load(self) -> AppData:
        if not self.path.exists():
            return AppData()
        return AppData.model_validate_json(self.path.read_text(encoding="utf-8"))

    def _save(self, data: AppData) -> None:
        atomic_write_text(self.path, json.dumps(data.model_dump(mode="json"), indent=2) + "\n")

    def read(self) -> AppData:
        with self._lock:
            return self._load()

    @contextmanager
    def transaction(self) -> Iterator[AppData]:
        """Yield the current data; persist it on normal exit, discard on error."""
        with self._lock:
            data = self._load()
            yield data
            self._save(data)

    # ── settings ───────────────────────────────────────────────────────────────

    def get_settings(self) -> AppSettings:
        return self.read().settings

    def update_settings(self, **changes: Any) -> AppSettings:
        with self.transaction() as data:
            data.settings = AppSettings.model_validate({**data.settings.model_dump(), **changes})
            return data.settings

    # ── projects ───────────────────────────────────────────────────────────────

    def upsert_project(self, slug: str, project: Project) -> None:
        with self.transaction() as data:
            data.projects[slug] = project

    # ── reviews ────────────────────────────────────────────────────────────────

    def add_review(self, entry: ReviewEntry) -> None:
        with self.transaction() as data:
            data.reviews.append(entry)

    def get_review(self, review_id: str) -> ReviewEntry:
        return _find(self.read().reviews, review_id)

    def find_review_by_run(self, run_id: str) -> ReviewEntry | None:
        return next((r for r in self.read().reviews if r.run_id == run_id), None)

    def update_review(self, review_id: str, **changes: Any) -> ReviewEntry:
        with self.transaction() as data:
            return _update(data.reviews, review_id, changes)

    # ── issue comments ─────────────────────────────────────────────────────────

    def add_issue_comment(self, entry: IssueCommentEntry) -> None:
        with self.transaction() as data:
            data.issue_comments.append(entry)

    def get_issue_comment(self, comment_id: str) -> IssueCommentEntry:
        return _find(self.read().issue_comments, comment_id)

    def find_issue_comment_by_run(self, run_id: str) -> IssueCommentEntry | None:
        return next((c for c in self.read().issue_comments if c.run_id == run_id), None)

    def update_issue_comment(self, comment_id: str, **changes: Any) -> IssueCommentEntry:
        with self.transaction() as data:
            return _update(data.issue_comments, comment_id, changes)


def _find[T: ReviewEntry | IssueCommentEntry](items: list[T], item_id: str) -> T:
    for item in items:
        if item.id == item_id:
            return item
    raise NotFoundError(item_id)


def _update[T: ReviewEntry | IssueCommentEntry](
    items: list[T], item_id: str, changes: dict[str, Any]
) -> T:
    for i, item in enumerate(items):
        if item.id == item_id:
            items[i] = type(item).model_validate({**item.model_dump(), **changes})
            return items[i]
    raise NotFoundError(item_id)


@lru_cache
def get_store() -> Store:
    return Store(get_settings().data_file)
