"""API-only review mode: read a pull request through the GitHub API, no clone.

Same answers the local tools give, from different sources:

- diff: compare API at the reviewed commit (``base...head``, like ``git diff``);
  if GitHub won't render it (too big), rebuilt from the per-file patches
- files: contents API at the head commit; listing: git trees API
- history: commits API
- search: GitHub code search, which is literal text, covers the default branch
  only and needs a token (the tool description says so)
"""

import json
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath
from typing import Any

from app.core.git_service import FileSlice, LogEntry, PathOutsideRepoError
from app.core.github_client import GitHubClient, GitHubError
from app.core.url_parser import project_slug

ENV_VAR = "AUTO_REVIEWER_REMOTE"
MAX_FILE_CHARS = 60_000


@dataclass(frozen=True)
class RemoteTarget:
    owner: str
    repo: str
    number: int
    head_sha: str
    base_ref: str

    @property
    def slug(self) -> str:
        return project_slug(self.owner, self.repo)

    def to_env(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_env(cls, value: str) -> "RemoteTarget":
        return cls(**json.loads(value))


def _clean_path(path: str) -> str:
    """Repo-relative POSIX path ("" for the root); refuse anything that could escape."""
    raw = path.strip()
    if raw in ("", "."):
        return ""
    p = PurePosixPath(raw)
    if p.is_absolute() or ".." in p.parts:
        raise PathOutsideRepoError(f"Path escapes the repository: {path!r}")
    parts = [part for part in p.parts if part != "."]
    if ".git" in parts:
        raise PathOutsideRepoError("Access to .git is not allowed")
    return "/".join(parts)


def diff_from_pull_files(files: list[dict[str, Any]]) -> str:
    """Rebuild a unified diff from ``GET /pulls/{n}/files`` entries."""
    out: list[str] = []
    for f in files:
        path = f["filename"]
        prev = f.get("previous_filename") or path
        status = f.get("status")
        patch = f.get("patch")
        out.append(f"diff --git a/{prev} b/{path}")
        if status == "renamed":
            out += [f"rename from {prev}", f"rename to {path}"]
        if patch is None:
            if status != "renamed" or f.get("changes"):
                out.append(f"Binary files a/{prev} and b/{path} differ")
            continue
        if status == "added":
            out += ["new file mode 100644", "--- /dev/null", f"+++ b/{path}"]
        elif status == "removed":
            out += ["deleted file mode 100644", f"--- a/{prev}", "+++ /dev/null"]
        else:
            out += [f"--- a/{prev}", f"+++ b/{path}"]
        out.append(patch.rstrip("\n"))
    return "\n".join(out) + "\n" if out else ""


@dataclass
class RemoteRepo:
    target: RemoteTarget
    token: str | None
    _diff: str | None = None
    _tree: list[dict[str, Any]] | None = None
    _files: dict[str, str] = field(default_factory=dict)

    def _gh(self) -> GitHubClient:
        return GitHubClient(self.token, read_only=True)

    async def diff_text(self) -> str:
        if self._diff is None:
            t = self.target
            async with self._gh() as gh:
                try:
                    self._diff = await gh.compare_diff(t.owner, t.repo, t.base_ref, t.head_sha)
                except GitHubError as e:
                    if e.status not in (406, 422, 500, 502, 503):
                        raise
                    # too large to render as one diff: rebuild it from per-file patches
                    files = await gh.list_pull_files(t.owner, t.repo, t.number)
                    self._diff = diff_from_pull_files(files)
        return self._diff

    async def read_file(
        self, path: str, start_line: int | None = None, end_line: int | None = None
    ) -> FileSlice:
        clean = _clean_path(path)
        if clean not in self._files:
            t = self.target
            async with self._gh() as gh:
                try:
                    self._files[clean] = await gh.get_file_text(t.owner, t.repo, clean, t.head_sha)
                except GitHubError as e:
                    if e.status == 404:
                        raise FileNotFoundError(path) from e
                    raise
        lines = self._files[clean].splitlines()
        start = max(1, start_line or 1)
        end = min(len(lines), end_line or len(lines))
        content, size, last, truncated = [], 0, start - 1, False
        for i in range(start - 1, end):
            size += len(lines[i]) + 1
            if size > MAX_FILE_CHARS:
                truncated = True
                break
            content.append(lines[i])
            last = i + 1
        return FileSlice(path, start, last, len(lines), "\n".join(content), truncated)

    async def _load_tree(self) -> list[dict[str, Any]]:
        if self._tree is None:
            t = self.target
            async with self._gh() as gh:
                self._tree, _truncated = await gh.get_tree(t.owner, t.repo, t.head_sha)
        return self._tree

    async def list_files(self, subpath: str = ".", max_depth: int | None = 2) -> list[str]:
        base = _clean_path(subpath)
        prefix = f"{base}/" if base else ""
        files = [
            e["path"]
            for e in await self._load_tree()
            if e.get("type") == "blob" and e["path"].startswith(prefix)
        ]
        if max_depth is None:
            return sorted(files)
        base_depth = len(PurePosixPath(base).parts) if base else 0
        result: set[str] = set()
        for f in files:
            parts = PurePosixPath(f).parts
            if len(parts) - base_depth <= max_depth:
                result.add(f)
            else:
                result.add("/".join(parts[: base_depth + max_depth]) + "/")
        return sorted(result)

    async def search(self, text: str, max_results: int = 30) -> list[dict[str, Any]]:
        if not self.token:
            raise PermissionError("GitHub code search needs a token; read files directly instead")
        t = self.target
        async with self._gh() as gh:
            items = await gh.search_code(t.owner, t.repo, text, max_results)
        out = []
        for it in items:
            fragments = [m.get("fragment", "") for m in it.get("text_matches") or []]
            out.append({"path": it["path"], "text": (fragments[0] if fragments else "")[:300]})
        return out

    async def log(self, path: str | None = None, limit: int = 20) -> list[LogEntry]:
        clean = _clean_path(path) if path else None
        t = self.target
        async with self._gh() as gh:
            commits = await gh.list_commits(t.owner, t.repo, t.head_sha, clean or None, limit)
        entries = []
        for c in commits:
            commit = c.get("commit") or {}
            author = commit.get("author") or {}
            subject = (commit.get("message") or "").splitlines()[:1]
            entries.append(
                LogEntry(c["sha"], author.get("name", ""), author.get("date", ""), "".join(subject))
            )
        return entries
