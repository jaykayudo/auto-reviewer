"""Per-process MCP server context, read from env vars.

The backend launches the server for an agent run with:

- ``AUTO_REVIEWER_PROFILE=app``: read-only repo tools + submit tools only. No
  clone/checkout (prep is done by the backend).
- ``AUTO_REVIEWER_RUN_ID``: links the submitted draft to the run.
- ``AUTO_REVIEWER_ACCOUNT``: GitHub username; its token is resolved here from
  ``.env``, so tokens never pass through the agent's configuration.
- ``AUTO_REVIEWER_AGENT``: label recorded on drafts, e.g. ``acp:claude-code``.

Run standalone (e.g. from Claude Desktop) the profile defaults to ``addon``:
the same tools plus clone/checkout, acting as the active account.

No profile can post to GitHub: submit tools only save draft files, and the
GitHub client here is read-only (it refuses anything but GET). Publishing is
done by the user through the app's HTTP API.
"""

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError

from app.core.accounts import resolve_token
from app.core.github_client import GitHubClient, PullRequest
from app.core.models import AgentInfo
from app.core.remote_repo import ENV_VAR as REMOTE_ENV
from app.core.remote_repo import RemoteRepo, RemoteTarget
from app.core.url_parser import PRRef
from app.core.workspace import Workspace

Profile = Literal["app", "addon"]
PR_CACHE_TTL = 300.0


@dataclass
class ServerContext:
    ws: Workspace
    profile: Profile = "addon"
    run_id: str | None = None
    fixed_account: str | None = None  # None → follow the active account in data.json
    agent: str = "mcp:addon"
    # API-only review: this PR is read through the GitHub API instead of a clone
    remote: RemoteTarget | None = None
    _remote_repo: RemoteRepo | None = None
    _pr_cache: dict[PRRef, tuple[float, PullRequest]] = field(default_factory=dict)

    @classmethod
    def from_env(cls, ws: Workspace | None = None) -> "ServerContext":
        ws = ws or Workspace.from_env()
        profile = os.environ.get("AUTO_REVIEWER_PROFILE", "addon")
        if profile not in ("app", "addon"):
            raise ValueError(f"AUTO_REVIEWER_PROFILE must be 'app' or 'addon', got {profile!r}")
        return cls(
            ws=ws,
            profile=profile,  # type: ignore[arg-type]
            run_id=os.environ.get("AUTO_REVIEWER_RUN_ID") or None,
            fixed_account=os.environ.get("AUTO_REVIEWER_ACCOUNT") or None,
            agent=os.environ.get("AUTO_REVIEWER_AGENT") or "mcp:addon",
            remote=RemoteTarget.from_env(r) if (r := os.environ.get(REMOTE_ENV)) else None,
        )

    @property
    def account(self) -> str | None:
        return self.fixed_account or self.ws.store.read().active_account

    @property
    def token(self) -> str | None:
        return resolve_token(self.account).token if self.account else None

    def require_token(self) -> str:
        account = self.account
        if not account:
            raise ToolError("No GitHub account selected. Add one in the Auto Reviewer settings.")
        token = resolve_token(account).token
        if not token:
            raise ToolError(f"No GitHub token found for {account!r} in .env")
        return token

    def github(self) -> GitHubClient:
        return GitHubClient(self.token, read_only=True)

    def agent_info(self) -> AgentInfo:
        mode, _, rest = self.agent.partition(":")
        if mode not in ("acp", "api", "mcp"):
            mode, rest = "mcp", self.agent
        name, _, model = rest.partition(":")
        return AgentInfo(mode=mode, name=name or "unknown", model=model or None)  # type: ignore[arg-type]

    async def get_pull(self, ref: PRRef) -> PullRequest:
        now = time.monotonic()
        cached = self._pr_cache.get(ref)
        if cached and now - cached[0] < PR_CACHE_TTL:
            return cached[1]
        async with self.github() as gh:
            pr = await gh.get_pull(ref.owner, ref.repo, ref.number)
        self._pr_cache[ref] = (now, pr)
        return pr

    def is_remote(self, project: str) -> bool:
        return self.remote is not None and project == self.remote.slug

    def remote_repo(self) -> RemoteRepo:
        assert self.remote is not None
        if self._remote_repo is None:
            self._remote_repo = RemoteRepo(self.remote, self.token)
        return self._remote_repo

    def project_dir(self, project: str) -> Path:
        """Path of a cloned project; raises a model-readable error if it isn't cloned."""
        if "/" in project or project in ("", ".", ".."):
            raise ToolError(f"Invalid project name {project!r}; expected '{{owner}}_{{repo}}'")
        path = self.ws.project_path(project)
        if not (path / ".git").is_dir():
            hint = (
                "call clone_or_sync_repo first"
                if self.profile == "addon"
                else "it should have been prepared before this run"
            )
            raise ToolError(f"Project {project!r} is not cloned; {hint}.")
        return path
