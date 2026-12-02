"""Async GitHub REST client (httpx). No ``gh`` CLI involved."""

import os
import re
from datetime import UTC, datetime
from typing import Any, Self
from urllib.parse import quote

import httpx
from pydantic import BaseModel

API_URL = "https://api.github.com"
API_VERSION = "2022-11-28"
_NEXT_LINK_RE = re.compile(r'<([^>]+)>;\s*rel="next"')


class ReadOnlyClientError(RuntimeError):
    """A write was attempted through a read-only client (e.g. from the MCP server)."""


class GitHubError(Exception):
    def __init__(
        self,
        status: int,
        message: str,
        *,
        rate_limited: bool = False,
        reset_at: datetime | None = None,
    ) -> None:
        super().__init__(f"GitHub API {status}: {message}")
        self.status = status
        self.message = message
        self.rate_limited = rate_limited
        self.reset_at = reset_at  # when a rate limit resets (UTC)


# ── Response models (only the fields we use) ──────────────────────────────────


class PullRequest(BaseModel):
    number: int
    title: str
    body: str | None
    state: str  # open | closed
    merged: bool
    draft: bool
    author: str | None
    html_url: str
    base_ref: str
    base_sha: str
    head_ref: str
    head_sha: str
    head_repo: str | None  # "owner/repo" of the head (fork), None if the fork was deleted

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> Self:
        head_repo = d["head"].get("repo")
        return cls(
            number=d["number"],
            title=d["title"],
            body=d.get("body"),
            state=d["state"],
            merged=bool(d.get("merged") or d.get("merged_at")),
            draft=bool(d.get("draft")),
            author=(d.get("user") or {}).get("login"),
            html_url=d["html_url"],
            base_ref=d["base"]["ref"],
            base_sha=d["base"]["sha"],
            head_ref=d["head"]["ref"],
            head_sha=d["head"]["sha"],
            head_repo=head_repo["full_name"] if head_repo else None,
        )


class Issue(BaseModel):
    number: int
    title: str
    body: str | None
    state: str
    author: str | None
    html_url: str
    labels: list[str]
    assignees: list[str]
    is_pull_request: bool

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> Self:
        return cls(
            number=d["number"],
            title=d["title"],
            body=d.get("body"),
            state=d["state"],
            author=(d.get("user") or {}).get("login"),
            html_url=d["html_url"],
            labels=[lbl["name"] if isinstance(lbl, dict) else lbl for lbl in d.get("labels", [])],
            assignees=[a["login"] for a in d.get("assignees") or []],
            is_pull_request="pull_request" in d,
        )


class Comment(BaseModel):
    """An issue/PR conversation comment, a review, or an inline review comment."""

    id: int
    kind: str  # "issue_comment" | "review" | "review_comment"
    author: str | None
    body: str
    created_at: datetime | None
    html_url: str | None
    path: str | None = None
    line: int | None = None
    state: str | None = None  # review state, e.g. APPROVED

    @classmethod
    def from_api(cls, d: dict[str, Any], kind: str) -> Self:
        return cls(
            id=d["id"],
            kind=kind,
            author=(d.get("user") or {}).get("login"),
            body=d.get("body") or "",
            created_at=d.get("created_at") or d.get("submitted_at"),
            html_url=d.get("html_url"),
            path=d.get("path"),
            line=d.get("line") or d.get("original_line"),
            state=d.get("state"),
        )


class IssueWithBody(BaseModel):
    owner: str
    repo: str
    number: int
    title: str
    body: str
    state: str
    url: str


_CLOSING_ISSUES_QUERY = """
query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      closingIssuesReferences(first: 10) {
        nodes { number title body state url repository { name owner { login } } }
      }
    }
  }
}
"""


class Repository(BaseModel):
    full_name: str
    default_branch: str
    private: bool
    html_url: str


# ── Client ─────────────────────────────────────────────────────────────────────


class GitHubClient:
    """Use as ``async with GitHubClient(token) as gh: ...``. ``token`` may be None
    for anonymous (public, low rate-limit) access. ``GITHUB_API_URL`` overrides the
    API base (e.g. GitHub Enterprise ``https://host/api/v3``)."""

    def __init__(
        self,
        token: str | None,
        *,
        base_url: str | None = None,
        timeout: float = 30.0,
        max_pages: int = 20,
        read_only: bool = False,
    ) -> None:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "auto-reviewer",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        base_url = base_url or os.environ.get("GITHUB_API_URL") or API_URL
        self._http = httpx.AsyncClient(base_url=base_url, headers=headers, timeout=timeout)
        self._max_pages = max_pages
        self.read_only = read_only
        self.authenticated = bool(token)
        self._graphql_url = (
            base_url[: -len("/v3")] + "/graphql"
            if base_url.endswith("/v3")
            else base_url + "/graphql"
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    # ── transport ──────────────────────────────────────────────────────────────

    async def _request(
        self, method: str, url: str, *, _read: bool = False, **kwargs: Any
    ) -> httpx.Response:
        if self.read_only and method != "GET" and not _read:
            raise ReadOnlyClientError(f"Refusing {method} {url}: this GitHub client is read-only")
        res = await self._http.request(method, url, **kwargs)
        if res.is_success:
            return res
        try:
            payload = res.json()
            message = payload.get("message", res.text)
            if errors := payload.get("errors"):
                message = f"{message} — {errors}"
        except ValueError:
            message = res.text
        rate_limited = res.status_code in (403, 429) and (
            res.headers.get("x-ratelimit-remaining") == "0" or "rate limit" in message.lower()
        )
        reset = res.headers.get("x-ratelimit-reset")
        reset_at = datetime.fromtimestamp(int(reset), UTC) if reset and reset.isdigit() else None
        raise GitHubError(res.status_code, message, rate_limited=rate_limited, reset_at=reset_at)

    async def _get(self, url: str, **params: Any) -> Any:
        return (await self._request("GET", url, params=params or None)).json()

    async def _get_paginated(self, url: str, **params: Any) -> list[Any]:
        items: list[Any] = []
        next_url: str | None = url
        query: dict[str, Any] | None = {"per_page": 100, **params}
        for _ in range(self._max_pages):
            if next_url is None:
                break
            res = await self._request("GET", next_url, params=query)
            items.extend(res.json())
            m = _NEXT_LINK_RE.search(res.headers.get("link", ""))
            next_url = m.group(1) if m else None
            query = None  # the "next" link already carries the query string
        return items

    # ── users / repos ──────────────────────────────────────────────────────────

    async def get_authenticated_user(self) -> str:
        """Return the login that owns the token."""
        return (await self._get("/user"))["login"]

    async def get_repo(self, owner: str, repo: str) -> Repository:
        return Repository.model_validate(await self._get(f"/repos/{owner}/{repo}"))

    # ── pull requests ──────────────────────────────────────────────────────────

    async def get_pull(self, owner: str, repo: str, number: int) -> PullRequest:
        return PullRequest.from_api(await self._get(f"/repos/{owner}/{repo}/pulls/{number}"))

    async def list_pull_reviews(self, owner: str, repo: str, number: int) -> list[Comment]:
        data = await self._get_paginated(f"/repos/{owner}/{repo}/pulls/{number}/reviews")
        return [Comment.from_api(d, "review") for d in data]

    async def list_pull_review_comments(self, owner: str, repo: str, number: int) -> list[Comment]:
        data = await self._get_paginated(f"/repos/{owner}/{repo}/pulls/{number}/comments")
        return [Comment.from_api(d, "review_comment") for d in data]

    async def create_review(
        self,
        owner: str,
        repo: str,
        number: int,
        *,
        commit_id: str,
        event: str,
        body: str,
        comments: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Post a whole review (summary body + inline comments) in one request."""
        payload: dict[str, Any] = {"commit_id": commit_id, "event": event, "body": body}
        if comments:
            payload["comments"] = comments
        res = await self._request(
            "POST", f"/repos/{owner}/{repo}/pulls/{number}/reviews", json=payload
        )
        return res.json()

    async def get_closing_issues(self, owner: str, repo: str, number: int) -> list[IssueWithBody]:
        """Issues the PR is linked to close (GraphQL ``closingIssuesReferences``: closing
        keywords and manual links). Needs a token; GraphQL rejects anonymous calls."""
        res = await self._request(
            "POST",
            self._graphql_url,
            _read=True,  # a fixed query, never a mutation
            json={
                "query": _CLOSING_ISSUES_QUERY,
                "variables": {"owner": owner, "repo": repo, "number": number},
            },
        )
        payload = res.json()
        if payload.get("errors"):
            raise GitHubError(res.status_code, str(payload["errors"])[:300])
        pr = ((payload.get("data") or {}).get("repository") or {}).get("pullRequest") or {}
        nodes = (pr.get("closingIssuesReferences") or {}).get("nodes") or []
        return [
            IssueWithBody(
                owner=n["repository"]["owner"]["login"],
                repo=n["repository"]["name"],
                number=n["number"],
                title=n["title"],
                body=n.get("body") or "",
                state=n["state"].lower(),
                url=n["url"],
            )
            for n in nodes
        ]

    # ── repository content (API-only review mode) ─────────────────────────────

    async def compare_diff(self, owner: str, repo: str, base: str, head: str) -> str:
        """Unified diff of ``head`` against its merge base with ``base`` (three-dot),
        the same diff ``git diff base...head`` gives."""
        res = await self._request(
            "GET",
            f"/repos/{owner}/{repo}/compare/{base}...{head}",
            headers={"Accept": "application/vnd.github.diff"},
        )
        return res.text

    async def list_pull_files(self, owner: str, repo: str, number: int) -> list[dict[str, Any]]:
        """Changed files with per-file patches (up to 3,000 files; very large files
        come without a patch)."""
        return await self._get_paginated(f"/repos/{owner}/{repo}/pulls/{number}/files")

    async def get_file_text(self, owner: str, repo: str, path: str, ref: str) -> str:
        """A file's content at ``ref`` (raw)."""
        res = await self._request(
            "GET",
            f"/repos/{owner}/{repo}/contents/{quote(path)}",
            params={"ref": ref},
            headers={"Accept": "application/vnd.github.raw"},
        )
        return res.content.decode("utf-8", errors="replace")

    async def get_tree(self, owner: str, repo: str, ref: str) -> tuple[list[dict[str, Any]], bool]:
        """All entries of the tree at ``ref`` and whether GitHub truncated the list."""
        data = await self._get(f"/repos/{owner}/{repo}/git/trees/{ref}", recursive="1")
        return data.get("tree", []), bool(data.get("truncated"))

    async def list_commits(
        self, owner: str, repo: str, ref: str, path: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"sha": ref, "per_page": min(limit, 100)}
        if path:
            params["path"] = path
        return (await self._get(f"/repos/{owner}/{repo}/commits", **params))[:limit]

    async def search_code(
        self, owner: str, repo: str, text: str, limit: int = 30
    ) -> list[dict[str, Any]]:
        """GitHub code search (literal text, default branch only, needs a token)."""
        res = await self._request(
            "GET",
            "/search/code",
            params={"q": f'"{text}" repo:{owner}/{repo}', "per_page": min(limit, 100)},
            headers={"Accept": "application/vnd.github.text-match+json"},
        )
        return res.json().get("items", [])[:limit]

    # ── issues ─────────────────────────────────────────────────────────────────

    async def get_issue(self, owner: str, repo: str, number: int) -> Issue:
        return Issue.from_api(await self._get(f"/repos/{owner}/{repo}/issues/{number}"))

    async def list_issue_comments(self, owner: str, repo: str, number: int) -> list[Comment]:
        data = await self._get_paginated(f"/repos/{owner}/{repo}/issues/{number}/comments")
        return [Comment.from_api(d, "issue_comment") for d in data]

    async def list_issue_timeline(self, owner: str, repo: str, number: int) -> list[dict[str, Any]]:
        return await self._get_paginated(f"/repos/{owner}/{repo}/issues/{number}/timeline")

    async def create_issue_comment(
        self, owner: str, repo: str, number: int, body: str
    ) -> dict[str, Any]:
        res = await self._request(
            "POST", f"/repos/{owner}/{repo}/issues/{number}/comments", json={"body": body}
        )
        return res.json()
