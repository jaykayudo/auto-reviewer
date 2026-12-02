import json

import httpx
import pytest
import respx

from app.core.github_client import GitHubClient, GitHubError

API = "https://api.github.com"


def _pr(**overrides) -> dict:
    pr = {
        "number": 7,
        "title": "Add feature",
        "body": None,
        "state": "open",
        "merged": False,
        "draft": False,
        "user": {"login": "alice"},
        "html_url": "https://github.com/acme/widgets/pull/7",
        "base": {"ref": "main", "sha": "b" * 40},
        "head": {"ref": "feature", "sha": "h" * 40, "repo": {"full_name": "alice/widgets"}},
    }
    pr.update(overrides)
    return pr


@respx.mock
async def test_get_pull() -> None:
    respx.get(f"{API}/repos/acme/widgets/pulls/7").mock(
        return_value=httpx.Response(200, json=_pr())
    )
    async with GitHubClient("tok") as gh:
        pr = await gh.get_pull("acme", "widgets", 7)
    assert (pr.author, pr.base_ref, pr.head_sha, pr.head_repo) == (
        "alice",
        "main",
        "h" * 40,
        "alice/widgets",
    )


@respx.mock
async def test_get_pull_deleted_fork() -> None:
    head = {"ref": "feature", "sha": "h" * 40, "repo": None}
    respx.get(f"{API}/repos/acme/widgets/pulls/7").mock(
        return_value=httpx.Response(200, json=_pr(head=head, user=None))
    )
    async with GitHubClient(None) as gh:
        pr = await gh.get_pull("acme", "widgets", 7)
    assert pr.head_repo is None and pr.author is None


@respx.mock
async def test_anonymous_client_sends_no_auth() -> None:
    route = respx.get(f"{API}/repos/acme/widgets/pulls/7").mock(
        return_value=httpx.Response(200, json=_pr())
    )
    async with GitHubClient(None) as gh:
        await gh.get_pull("acme", "widgets", 7)
    headers = route.calls.last.request.headers
    assert "Authorization" not in headers
    assert headers["X-GitHub-Api-Version"] == "2022-11-28"


@respx.mock
async def test_pagination_follows_link_header() -> None:
    url = f"{API}/repos/acme/widgets/issues/3/comments"
    page2 = f"{url}?per_page=100&page=2"
    comment = {"user": {"login": "bob"}, "body": "hi", "created_at": "2026-01-01T00:00:00Z"}
    respx.get(url, params={"page": "2"}).mock(
        return_value=httpx.Response(200, json=[{"id": 3, **comment}])
    )
    respx.get(url).mock(
        return_value=httpx.Response(
            200,
            json=[{"id": 1, **comment}, {"id": 2, **comment}],
            headers={"Link": f'<{page2}>; rel="next", <{page2}>; rel="last"'},
        )
    )
    async with GitHubClient("tok") as gh:
        comments = await gh.list_issue_comments("acme", "widgets", 3)
    assert [c.id for c in comments] == [1, 2, 3]
    assert comments[0].kind == "issue_comment" and comments[0].author == "bob"


@respx.mock
async def test_get_issue() -> None:
    respx.get(f"{API}/repos/acme/widgets/issues/3").mock(
        return_value=httpx.Response(
            200,
            json={
                "number": 3,
                "title": "Bug",
                "body": "x",
                "state": "open",
                "user": {"login": "carol"},
                "html_url": "https://github.com/acme/widgets/issues/3",
                "labels": [{"name": "good first issue"}],
                "assignees": [{"login": "dave"}],
            },
        )
    )
    async with GitHubClient("tok") as gh:
        issue = await gh.get_issue("acme", "widgets", 3)
    assert issue.labels == ["good first issue"]
    assert issue.assignees == ["dave"]
    assert not issue.is_pull_request


@respx.mock
async def test_errors() -> None:
    respx.get(f"{API}/repos/acme/widgets/pulls/1").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    respx.get(f"{API}/repos/acme/widgets/pulls/2").mock(
        return_value=httpx.Response(
            403,
            json={"message": "API rate limit exceeded"},
            headers={"x-ratelimit-remaining": "0"},
        )
    )
    async with GitHubClient("tok") as gh:
        with pytest.raises(GitHubError) as e404:
            await gh.get_pull("acme", "widgets", 1)
        with pytest.raises(GitHubError) as e403:
            await gh.get_pull("acme", "widgets", 2)
    assert (e404.value.status, e404.value.rate_limited) == (404, False)
    assert (e403.value.status, e403.value.rate_limited) == (403, True)


@respx.mock
async def test_create_review_single_request() -> None:
    route = respx.post(f"{API}/repos/acme/widgets/pulls/7/reviews").mock(
        return_value=httpx.Response(200, json={"id": 99, "html_url": "https://x/review"})
    )
    comments = [{"path": "src/app.py", "line": 2, "side": "RIGHT", "body": "nit"}]
    async with GitHubClient("tok") as gh:
        res = await gh.create_review(
            "acme",
            "widgets",
            7,
            commit_id="h" * 40,
            event="COMMENT",
            body="LGTM",
            comments=comments,
        )
    assert res["id"] == 99
    assert route.call_count == 1
    assert json.loads(route.calls.last.request.content) == {
        "commit_id": "h" * 40,
        "event": "COMMENT",
        "body": "LGTM",
        "comments": comments,
    }


@respx.mock
async def test_create_review_422_surfaces_errors() -> None:
    respx.post(f"{API}/repos/acme/widgets/pulls/7/reviews").mock(
        return_value=httpx.Response(
            422,
            json={"message": "Unprocessable Entity", "errors": ["Line could not be resolved"]},
        )
    )
    async with GitHubClient("tok") as gh:
        with pytest.raises(GitHubError) as exc:
            await gh.create_review(
                "acme", "widgets", 7, commit_id="h", event="COMMENT", body="b", comments=[]
            )
    assert exc.value.status == 422
    assert "Line could not be resolved" in exc.value.message


@respx.mock
async def test_create_issue_comment() -> None:
    route = respx.post(f"{API}/repos/acme/widgets/issues/3/comments").mock(
        return_value=httpx.Response(201, json={"id": 5, "html_url": "https://x/c"})
    )
    async with GitHubClient("tok") as gh:
        res = await gh.create_issue_comment("acme", "widgets", 3, "Can I take this?")
    assert res["id"] == 5
    assert json.loads(route.calls.last.request.content) == {"body": "Can I take this?"}
