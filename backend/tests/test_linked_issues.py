import json

import httpx
import pytest
import respx
from mcp import Client

from app.core.github_client import GitHubClient
from app.core.linked_issues import find_linked_issues, parse_issue_refs
from app.core.review_files import load_review
from app.core.workspace import Workspace
from app.mcp_server.context import ServerContext
from app.mcp_server.server import create_server
from app.runs.events import Emitter
from app.workflows.review_workflow import run_review
from tests.conftest import API, PR_URL
from tests.test_workflows import REVIEW, Recorder, runner


@pytest.mark.parametrize(
    ("body", "refs"),
    [
        ("Fixes #12", [("o", "r", 12)]),
        ("closes other/lib#3 and resolves #4", [("other", "lib", 3), ("o", "r", 4)]),
        ("Fixed: https://github.com/a/b/issues/9", [("a", "b", 9)]),
        ("See https://github.com/a/b/issues/9 and fixes #9", [("a", "b", 9), ("o", "r", 9)]),
        ("Related to #5 (no keyword) and PR https://github.com/a/b/pull/2", []),
        ("Fixes #1\nfixes #1\nFIXES O/R#1", [("o", "r", 1)]),
        ("prefixes #3 and suffix", []),
        (None, []),
    ],
)
def test_parse_issue_refs(body: str | None, refs: list) -> None:
    assert parse_issue_refs(body, "o", "r") == refs


def _issue(number: int, **kw) -> dict:
    return {
        "number": number,
        "title": f"Issue {number}",
        "body": f"Body {number}",
        "state": "open",
        "user": {"login": "x"},
        "html_url": f"https://github.com/acme/widgets/issues/{number}",
        "labels": [],
        "assignees": [],
        **kw,
    }


def _graphql(*numbers: int) -> dict:
    nodes = [
        {
            "number": n,
            "title": f"Linked {n}",
            "body": f"Linked body {n}",
            "state": "OPEN",
            "url": f"https://github.com/acme/widgets/issues/{n}",
            "repository": {"name": "widgets", "owner": {"login": "acme"}},
        }
        for n in numbers
    ]
    return {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": nodes}}}}}


@respx.mock
async def test_find_linked_issues_merges_sources_and_skips_prs() -> None:
    gql = respx.post(f"{API}/graphql").mock(return_value=httpx.Response(200, json=_graphql(3)))
    respx.get(f"{API}/repos/acme/widgets/issues/4").mock(
        return_value=httpx.Response(200, json=_issue(4))
    )
    respx.get(f"{API}/repos/acme/widgets/issues/5").mock(
        return_value=httpx.Response(200, json=_issue(5, pull_request={"url": "x"}))
    )
    respx.get(f"{API}/repos/acme/widgets/issues/6").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    body = "Fixes #3, fixes #4, fixes #5, fixes #6"
    async with GitHubClient("tok", read_only=True) as gh:  # GraphQL read allowed read-only
        issues = await find_linked_issues(gh, "acme", "widgets", 7, body)
    assert [(i.number, i.title, i.state) for i in issues] == [
        (3, "Linked 3", "open"),
        (4, "Issue 4", "open"),
    ]
    sent = json.loads(gql.calls.last.request.content)
    assert sent["variables"] == {"owner": "acme", "repo": "widgets", "number": 7}
    assert sent["query"].lstrip().startswith("query")


@respx.mock
async def test_find_linked_issues_anonymous_and_graphql_errors() -> None:
    gql = respx.post(f"{API}/graphql").mock(
        return_value=httpx.Response(200, json={"errors": [{"message": "boom"}]})
    )
    respx.get(f"{API}/repos/acme/widgets/issues/4").mock(
        return_value=httpx.Response(200, json=_issue(4))
    )
    async with GitHubClient(None) as gh:  # no token: GraphQL is skipped
        assert [
            i.number for i in await find_linked_issues(gh, "acme", "widgets", 7, "fixes #4")
        ] == [4]
    assert gql.call_count == 0
    async with GitHubClient("tok") as gh:  # GraphQL error: falls back to the description
        assert [
            i.number for i in await find_linked_issues(gh, "acme", "widgets", 7, "fixes #4")
        ] == [4]


async def test_review_uses_linked_issue_context(ws: Workspace, gh: respx.Router) -> None:
    gh["graphql"].mock(return_value=httpx.Response(200, json=_graphql(3)))
    rec = Recorder()
    seen: list[str] = []
    r = runner(ws, [("tool", ("submit_review", REVIEW)), ("text", "done")])
    original = r.run

    async def spy(task, emit):
        seen.append(task.user_prompt)
        seen.append(task.system_prompt)
        return await original(task, emit)

    r.run = spy  # type: ignore[method-assign]
    entry = await run_review(
        ws, run_id="run_li", pr_url=PR_URL, account="bob", emit=Emitter("run_li", rec), runner=r
    )
    prompt, system = seen
    assert (
        '<linked_issue ref="#3" state="open">\n### Linked 3\n\nLinked body 3\n</linked_issue>'
        in prompt
    )
    assert "check the change against them" in system
    meta = next(d for d in rec.of("step.completed") if d["step"] == "metadata")
    assert meta["linked_issues"] == ["#3 Linked 3"]
    doc = load_review(ws.abs(entry.file))
    assert [(i.number, i.title) for i in doc.pr.linked_issues] == [(3, "Linked 3")]


async def test_mcp_linked_issues_tool(ws: Workspace, gh: respx.Router) -> None:
    gh["graphql"].mock(return_value=httpx.Response(200, json=_graphql(3)))
    server = create_server(ServerContext(ws=ws, profile="app", fixed_account="bob"))
    async with Client(server) as c:
        res = await c.call_tool("get_pr_linked_issues", {"pr_url": PR_URL})
    assert not res.is_error
    payload = res.structured_content
    items = payload.get("result", payload) if isinstance(payload, dict) else payload
    assert items[0]["ref"] == "acme/widgets#3" and items[0]["body"] == "Linked body 3"
