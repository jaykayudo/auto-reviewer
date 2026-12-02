"""Find the issues a pull request is linked to, with their title and description,
so the review can check the change against what the issue asked for.

Two sources, merged:
1. GitHub's own links (GraphQL ``closingIssuesReferences``): closing keywords and
   issues linked in the PR sidebar. Needs a token.
2. The PR description: closing keywords ("Fixes #12", "closes owner/repo#3") and
   GitHub issue URLs. Works anonymously for public repos.
"""

import re

from app.core.github_client import GitHubClient, GitHubError, IssueWithBody

MAX_LINKED_ISSUES = 5
MAX_ISSUE_BODY_CHARS = 4_000

_REF = (
    r"(?:https?://github\.com/(?P<u_owner>[\w.-]+)/(?P<u_repo>[\w.-]+)/issues/(?P<u_num>\d+)"
    r"|(?:(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+))?#(?P<num>\d+))"
)
_CLOSING_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+" + _REF, re.IGNORECASE
)
_ISSUE_URL_RE = re.compile(
    r"https?://github\.com/(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)/issues/(?P<num>\d+)"
)


def parse_issue_refs(body: str | None, owner: str, repo: str) -> list[tuple[str, str, int]]:
    """Issue references in a PR description, in order of appearance, deduplicated."""
    refs: list[tuple[int, tuple[str, str, int]]] = []
    for m in _CLOSING_RE.finditer(body or ""):
        if m["u_num"]:
            refs.append((m.start(), (m["u_owner"], m["u_repo"], int(m["u_num"]))))
        else:
            refs.append((m.start(), (m["owner"] or owner, m["repo"] or repo, int(m["num"]))))
    for m in _ISSUE_URL_RE.finditer(body or ""):
        refs.append((m.start(), (m["owner"], m["repo"], int(m["num"]))))
    out: list[tuple[str, str, int]] = []
    keys: set[tuple[str, str, int]] = set()
    for _, (o, r, n) in sorted(refs, key=lambda item: item[0]):
        if (k := (o.lower(), r.lower(), n)) not in keys:
            keys.add(k)
            out.append((o, r, n))
    return out


async def find_linked_issues(
    gh: GitHubClient,
    owner: str,
    repo: str,
    number: int,
    pr_body: str | None,
    limit: int = MAX_LINKED_ISSUES,
) -> list[IssueWithBody]:
    """Linked issues with bodies. Lookup failures are skipped: this is extra context,
    never a reason to fail a review."""
    found: dict[tuple[str, str, int], IssueWithBody] = {}

    def key(o: str, r: str, n: int) -> tuple[str, str, int]:
        return (o.lower(), r.lower(), n)

    if gh.authenticated:
        try:
            for issue in await gh.get_closing_issues(owner, repo, number):
                found.setdefault(key(issue.owner, issue.repo, issue.number), issue)
        except (GitHubError, ValueError, KeyError, TypeError):
            pass

    for o, r, n in parse_issue_refs(pr_body, owner, repo):
        if len(found) >= limit:
            break
        if key(o, r, n) in found or (key(o, r, n) == key(owner, repo, number)):
            continue
        try:
            issue = await gh.get_issue(o, r, n)
        except GitHubError:
            continue
        if issue.is_pull_request:
            continue
        found[key(o, r, n)] = IssueWithBody(
            owner=o,
            repo=r,
            number=n,
            title=issue.title,
            body=issue.body or "",
            state=issue.state,
            url=issue.html_url,
        )
    return list(found.values())[:limit]


def issue_label(issue: IssueWithBody, owner: str, repo: str) -> str:
    same = (issue.owner.lower(), issue.repo.lower()) == (owner.lower(), repo.lower())
    return f"#{issue.number}" if same else f"{issue.owner}/{issue.repo}#{issue.number}"
