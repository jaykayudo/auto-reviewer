"""Pydantic models shared by the backend, the MCP server and the agent runners.

Three groups:
- ``data.json`` state (accounts, settings, projects, history entries)
- review documents (``reviews/{project}/PR_{n}_{ts}.json``)
- issue comment documents (``issues/{project}/ISSUE_{n}_{ts}.md``)
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.core.utils import utc_now

# ── Shared literals ────────────────────────────────────────────────────────────

ItemStatus = Literal["draft", "published", "failed"]
AgentMode = Literal["acp", "api"]
# "mcp": the draft came from an external MCP client using the server as an addon
AgentKind = Literal["acp", "api", "mcp"]
AcpAgent = Literal["claude-code", "codex", "gemini", "custom"]
ApiProvider = Literal["anthropic", "openai", "openrouter", "google"]
ReviewEvent = Literal["COMMENT", "APPROVE", "REQUEST_CHANGES"]
Side = Literal["LEFT", "RIGHT"]
Severity = Literal["bug", "security", "performance", "style", "nit", "question", "praise"]

DEFAULT_DIFF_EXCLUDE_GLOBS = [
    "*.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "*.min.js",
    "*.min.css",
    "*.map",
    "dist/**",
    "build/**",
]


# ── data.json ──────────────────────────────────────────────────────────────────


class Account(BaseModel):
    username: str
    added_at: datetime = Field(default_factory=utc_now)


class AppSettings(BaseModel):
    agent_mode: AgentMode = "acp"
    acp_agent: AcpAgent = "claude-code"
    acp_custom_command: str | None = None
    api_provider: ApiProvider = "anthropic"
    api_model: str = "claude-sonnet-5-5"
    review_max_diff_chars: int = 120_000
    diff_exclude_globs: list[str] = Field(default_factory=lambda: list(DEFAULT_DIFF_EXCLUDE_GLOBS))


class Project(BaseModel):
    owner: str
    repo: str
    path: str  # relative to the repository root, e.g. "projects/vercel_next.js"
    default_branch: str | None = None
    last_synced_at: datetime | None = None


class HistoryEntry(BaseModel):
    id: str
    run_id: str | None = None
    project: str
    file: str  # relative to the repository root
    account: str | None = None
    agent: str | None = None  # e.g. "acp:claude-code" or "api:anthropic:claude-sonnet-5-5"
    status: ItemStatus = "draft"
    created_at: datetime = Field(default_factory=utc_now)
    published_at: datetime | None = None
    github_url: str | None = None


class ReviewEntry(HistoryEntry):
    pr_number: int
    pr_url: str
    pr_title: str = ""


class IssueCommentEntry(HistoryEntry):
    issue_number: int
    issue_url: str
    issue_title: str = ""


class AppData(BaseModel):
    version: int = 1
    active_account: str | None = None
    accounts: list[Account] = Field(default_factory=list)
    settings: AppSettings = Field(default_factory=AppSettings)
    projects: dict[str, Project] = Field(default_factory=dict)
    reviews: list[ReviewEntry] = Field(default_factory=list)
    issue_comments: list[IssueCommentEntry] = Field(default_factory=list)


# ── Review document ────────────────────────────────────────────────────────────


class LinkedIssue(BaseModel):
    """An issue the PR links (closing reference or issue URL in its description)."""

    owner: str
    repo: str
    number: int
    title: str = ""
    state: str = "open"
    url: str


class PRInfo(BaseModel):
    owner: str
    repo: str
    number: int
    url: str
    title: str = ""
    author: str | None = None
    base_ref: str
    head_ref: str
    head_sha: str
    state: str = "open"  # open | closed | merged
    linked_issues: list[LinkedIssue] = Field(default_factory=list)


class AgentInfo(BaseModel):
    mode: AgentKind
    name: str  # ACP agent key or API provider
    model: str | None = None
    usage: dict | None = None


class GeneralReview(BaseModel):
    summary: str
    suggested_event: ReviewEvent = "COMMENT"


class InlineComment(BaseModel):
    id: str
    side: Side = "RIGHT"
    line: int
    start_line: int | None = None
    start_side: Side | None = None
    severity: Severity = "nit"
    body: str
    included: bool = True


class FileReview(BaseModel):
    path: str
    summary: str = ""
    comments: list[InlineComment] = Field(default_factory=list)


class UnanchoredComment(BaseModel):
    path: str
    line: int | None = None
    body: str
    reason: str


class PublishedReview(BaseModel):
    review_id: int
    html_url: str
    event: ReviewEvent
    published_at: datetime = Field(default_factory=utc_now)
    comment_count: int = 0


class ReviewDocument(BaseModel):
    id: str
    run_id: str | None = None
    pr: PRInfo
    account: str | None = None
    agent: AgentInfo | None = None
    instructions: str | None = None
    api_only: bool = False  # reviewed through the GitHub API, without a local clone
    created_at: datetime = Field(default_factory=utc_now)
    status: ItemStatus = "draft"
    general: GeneralReview
    files: list[FileReview] = Field(default_factory=list)
    unanchored: list[UnanchoredComment] = Field(default_factory=list)
    published: PublishedReview | None = None


# ── Issue comment document ─────────────────────────────────────────────────────


class IssuePrechecks(BaseModel):
    state: Literal["open", "closed"] = "open"
    assignees: list[str] = Field(default_factory=list)
    competing_requests: list[str] = Field(default_factory=list)
    linked_prs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class PublishedComment(BaseModel):
    comment_id: int
    html_url: str
    published_at: datetime = Field(default_factory=utc_now)


class IssueCommentDocument(BaseModel):
    """Frontmatter fields + markdown ``body`` of an ``ISSUE_{n}_{ts}.md`` file."""

    id: str
    run_id: str | None = None
    issue_url: str
    issue_number: int
    issue_title: str = ""
    account: str | None = None
    agent: str | None = None
    instructions: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    status: ItemStatus = "draft"
    prechecks: IssuePrechecks = Field(default_factory=IssuePrechecks)
    published: PublishedComment | None = None
    body: str = ""
