"""Parse GitHub pull request, issue and repository URLs."""

import re
from dataclasses import dataclass

# GitHub owners: alphanumerics and single hyphens (no underscores), so
# "{owner}_{repo}" is unambiguous when split on the first underscore.
_OWNER = r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))"
_REPO = r"(?P<repo>[A-Za-z0-9._-]+?)"
_PREFIX = r"^(?:https?://)?(?:www\.)?github\.com/"

_PR_RE = re.compile(_PREFIX + _OWNER + "/" + _REPO + r"/pull/(?P<number>\d+)(?:[/?#].*)?$")
_ISSUE_RE = re.compile(_PREFIX + _OWNER + "/" + _REPO + r"/issues/(?P<number>\d+)(?:[/?#].*)?$")
_REPO_RE = re.compile(_PREFIX + _OWNER + "/" + _REPO + r"(?:\.git)?/?(?:[?#].*)?$")


class InvalidGitHubURL(ValueError):
    pass


@dataclass(frozen=True)
class RepoRef:
    owner: str
    repo: str

    @property
    def slug(self) -> str:
        return project_slug(self.owner, self.repo)

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"


@dataclass(frozen=True)
class PRRef(RepoRef):
    number: int

    @property
    def url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}/pull/{self.number}"


@dataclass(frozen=True)
class IssueRef(RepoRef):
    number: int

    @property
    def url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}/issues/{self.number}"


def project_slug(owner: str, repo: str) -> str:
    """Folder name used under ``projects/``, ``reviews/`` and ``issues/``."""
    return f"{owner}_{repo}"


def _match(regex: re.Pattern[str], url: str, kind: str) -> re.Match[str]:
    m = regex.match(url.strip())
    if not m:
        raise InvalidGitHubURL(f"Not a GitHub {kind} URL: {url!r}")
    return m


def parse_pr_url(url: str) -> PRRef:
    m = _match(_PR_RE, url, "pull request")
    return PRRef(m["owner"], m["repo"], int(m["number"]))


def parse_issue_url(url: str) -> IssueRef:
    m = _match(_ISSUE_RE, url, "issue")
    return IssueRef(m["owner"], m["repo"], int(m["number"]))


def parse_repo_url(url: str) -> RepoRef:
    """Accept a repo URL, or any PR/issue URL (the repo part is returned)."""
    for regex in (_PR_RE, _ISSUE_RE, _REPO_RE):
        if m := regex.match(url.strip()):
            return RepoRef(m["owner"], m["repo"])
    raise InvalidGitHubURL(f"Not a GitHub repository URL: {url!r}")
