import json
import sys
from pathlib import Path

import httpx
import pytest
import respx
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from app.config import BACKEND_DIR
from app.core.git_service import GitService
from app.core.issue_files import load_issue_comment
from app.core.review_files import load_review
from app.core.store import Store
from app.core.workspace import Workspace
from app.mcp_server.context import ServerContext
from app.mcp_server.server import create_server
from tests.conftest import FakeRemote

API = "https://api.github.com"
PR_URL = "https://github.com/acme/widgets/pull/7"
ISSUE_URL = "https://github.com/acme/widgets/issues/3"


@pytest.fixture
def ws(tmp_path: Path, fake_remote: FakeRemote) -> Workspace:
    return Workspace(
        root=tmp_path,
        projects_dir=tmp_path / "projects",
        reviews_dir=tmp_path / "reviews",
        issues_dir=tmp_path / "issues",
        store=Store(tmp_path / "data" / "data.json"),
        git=GitService(tmp_path / "projects", remote_base=str(fake_remote.base)),
    )


@pytest.fixture
def gh(fake_remote: FakeRemote, monkeypatch: pytest.MonkeyPatch):
    """Mocked GitHub API for acme/widgets; the account 'bob' has a token."""
    monkeypatch.setenv("bob_API_KEY", "ghp_bob")
    pull = {
        "number": 7,
        "title": "Add util",
        "body": "adds helper",
        "state": "open",
        "merged": False,
        "draft": False,
        "user": {"login": "alice"},
        "html_url": PR_URL,
        "base": {"ref": "main", "sha": fake_remote.main_sha},
        "head": {"ref": "feature", "sha": fake_remote.pr_head_sha, "repo": None},
    }
    issue = {
        "number": 3,
        "title": "Greeting is rude",
        "body": "make it nicer",
        "state": "open",
        "user": {"login": "carol"},
        "html_url": ISSUE_URL,
        "labels": [],
        "assignees": [],
    }
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{API}/user").mock(return_value=httpx.Response(200, json={"login": "bob"}))
        router.get(f"{API}/repos/acme/widgets/pulls/7").mock(
            return_value=httpx.Response(200, json=pull)
        )
        router.get(f"{API}/repos/acme/widgets/issues/3").mock(
            return_value=httpx.Response(200, json=issue)
        )
        for path in ("pulls/7/reviews", "pulls/7/comments", "issues/7/comments"):
            router.get(f"{API}/repos/acme/widgets/{path}").mock(
                return_value=httpx.Response(200, json=[])
            )
        router.post(f"{API}/repos/acme/widgets/pulls/7/reviews", name="review").mock(
            return_value=httpx.Response(200, json={"id": 501, "html_url": f"{PR_URL}#r501"})
        )
        router.post(f"{API}/repos/acme/widgets/issues/3/comments", name="comment").mock(
            return_value=httpx.Response(201, json={"id": 77, "html_url": f"{ISSUE_URL}#c77"})
        )
        yield router


def server(ws: Workspace, profile: str = "addon", run_id: str | None = None):
    return create_server(
        ServerContext(ws=ws, profile=profile, run_id=run_id, fixed_account="bob", agent="acp:x")
    )


async def call(client: Client, name: str, **args):
    res = await client.call_tool(name, args)
    text = "\n".join(c.text for c in res.content if getattr(c, "text", None))
    return res, text


def data(res) -> dict:
    if res.structured_content is not None:
        sc = res.structured_content
        return sc.get("result", sc) if isinstance(sc, dict) else sc
    return json.loads(res.content[0].text)


GOOD_REVIEW = {
    "pr_url": PR_URL,
    "general_summary": "Adds a helper and changes the greeting.",
    "suggested_event": "COMMENT",
    "files": [
        {
            "path": "src/app.py",
            "summary": "Greeting now uses an f-string.",
            "comments": [{"line": 2, "severity": "question", "body": "Is `sys` used?"}],
        },
        {
            "path": "src/util.py",
            "comments": [
                {"line": 1, "start_line": None, "severity": "nit", "body": "Add a docstring"}
            ],
        },
    ],
}


async def test_profiles_expose_expected_tools(ws: Workspace) -> None:
    async with Client(server(ws, "app")) as c:
        app_tools = {t.name for t in (await c.list_tools()).tools}
    async with Client(server(ws, "addon")) as c:
        addon_tools = {t.name for t in (await c.list_tools()).tools}

    forbidden_in_app = {"clone_or_sync_repo", "checkout_pr", "checkout_default_branch"}
    forbidden_in_app |= {"post_review", "post_issue_comment"}
    assert not app_tools & forbidden_in_app
    assert {"submit_review", "get_pr_diff", "read_file"} <= app_tools
    assert addon_tools - app_tools == forbidden_in_app


async def test_addon_review_flow(ws: Workspace, gh, fake_remote: FakeRemote) -> None:
    async with Client(server(ws)) as c:
        res, _ = await call(c, "checkout_pr", pr_url=PR_URL)
        assert data(res) == {
            "project": "acme_widgets",
            "branch": "pr/7",
            "head_sha": fake_remote.pr_head_sha,
        }
        assert ws.store.read().projects["acme_widgets"].default_branch == "main"

        res, _ = await call(c, "list_changed_files", pr_url=PR_URL)
        assert {f["path"]: f["status"] for f in data(res)["files"]} == {
            "src/app.py": "modified",
            "src/util.py": "added",
        }

        _, diff = await call(c, "get_pr_diff", pr_url=PR_URL)
        assert diff.startswith("Annotated diff.")
        assert "### src/util.py (added, +2 -0)" in diff
        _, one = await call(c, "get_pr_diff", pr_url=PR_URL, path="src/util.py")
        assert "src/app.py" not in one.split("\n\n", 1)[1]

        _, text = await call(c, "read_file", project="acme_widgets", path="src/app.py")
        assert text.splitlines()[:3] == [
            "src/app.py (lines 1-6 of 6)",
            "1 | import os",
            "2 | import sys",
        ]
        res, _ = await call(c, "search_code", project="acme_widgets", pattern="def [a-z]+")
        assert {m["path"] for m in data(res)} == {"src/app.py", "src/util.py"}

        # an invalid anchor: nothing saved, nearest lines suggested
        bad = json.loads(json.dumps(GOOD_REVIEW))
        bad["files"][0]["comments"][0]["line"] = 40
        res, text = await call(c, "submit_review", **bad)
        assert res.is_error
        assert "Nothing was saved" in text and "Nearest valid RIGHT lines" in text
        assert ws.store.read().reviews == []

        res, _ = await call(c, "submit_review", **GOOD_REVIEW)
        assert not res.is_error
        out = data(res)
        assert out["inline_comments"] == 2

        entry = ws.store.get_review(out["review_id"])
        assert entry.file.startswith("reviews/acme_widgets/PR_7_")
        assert entry.agent == "acp:x" and entry.account == "bob"
        doc = load_review(ws.abs(entry.file))
        assert doc.pr.head_sha == fake_remote.pr_head_sha
        assert [c.id for f in doc.files for c in f.comments] == ["c1", "c2"]

        # publish: one request with summary body + inline comments
        res, _ = await call(c, "post_review", review_id=out["review_id"])
        assert not res.is_error, res
        sent = json.loads(gh["review"].calls.last.request.content)
        assert gh["review"].call_count == 1
        assert sent["commit_id"] == fake_remote.pr_head_sha
        assert sent["event"] == "COMMENT"
        assert sent["body"].startswith("Adds a helper")
        assert "### File notes" in sent["body"]
        assert sent["comments"] == [
            {
                "path": "src/app.py",
                "line": 2,
                "side": "RIGHT",
                "body": "**[question]** Is `sys` used?",
            },
            {
                "path": "src/util.py",
                "line": 1,
                "side": "RIGHT",
                "body": "**[nit]** Add a docstring",
            },
        ]
        entry = ws.store.get_review(out["review_id"])
        assert entry.status == "published" and entry.github_url == f"{PR_URL}#r501"

        res, text = await call(c, "post_review", review_id=out["review_id"])
        assert res.is_error and "already published" in text
        assert gh["review"].call_count == 1


async def test_move_invalid_to_general(ws: Workspace, gh) -> None:
    async with Client(server(ws)) as c:
        await call(c, "checkout_pr", pr_url=PR_URL)
        review = json.loads(json.dumps(GOOD_REVIEW))
        review["files"][0]["comments"][0]["line"] = 40
        review["move_invalid_to_general"] = True
        res, _ = await call(c, "submit_review", **review)
        assert data(res)["moved_to_general"] == 1
        doc = load_review(ws.abs(ws.store.get_review(data(res)["review_id"]).file))
        assert doc.unanchored[0].line == 40
        assert sum(len(f.comments) for f in doc.files) == 1


async def test_app_profile_resubmit_replaces_draft(ws: Workspace, gh) -> None:
    # the backend prepares the repo itself in app mode
    path = ws.git.clone_or_sync("acme", "widgets").path
    ws.git.checkout_pr(path, 7)

    async with Client(server(ws, "app", run_id="run_1")) as c:
        res1, _ = await call(c, "submit_review", **GOOD_REVIEW)
        second = {**GOOD_REVIEW, "general_summary": "Second take."}
        res2, _ = await call(c, "submit_review", **second)
    assert data(res1)["review_id"] == data(res2)["review_id"]
    reviews = ws.store.read().reviews
    assert len(reviews) == 1 and reviews[0].run_id == "run_1"
    assert load_review(ws.abs(reviews[0].file)).general.summary == "Second take."
    assert len(list((ws.reviews_dir / "acme_widgets").iterdir())) == 1


async def test_issue_comment_flow(ws: Workspace, gh) -> None:
    async with Client(server(ws)) as c:
        res, _ = await call(c, "clone_or_sync_repo", repo_url=ISSUE_URL)
        assert data(res)["project"] == "acme_widgets"
        _, guide = await call(c, "get_contributing_guidelines", project="acme_widgets")
        assert "No contributing guidelines" in guide

        res, _ = await call(
            c,
            "submit_issue_comment",
            issue_url=ISSUE_URL,
            body="I'd like to work on this.\n\nCould I be assigned?",
            warnings=["Check the tone guide"],
        )
        out = data(res)
        doc = load_issue_comment(ws.abs(out["file"]))
        assert doc.issue_title == "Greeting is rude"
        assert doc.prechecks.warnings == ["Check the tone guide"]
        assert out["file"].startswith("issues/acme_widgets/ISSUE_3_")

        res, _ = await call(c, "post_issue_comment", issue_comment_id=out["issue_comment_id"])
        assert data(res)["url"] == f"{ISSUE_URL}#c77"
        sent = json.loads(gh["comment"].calls.last.request.content)
        assert sent == {"body": "I'd like to work on this.\n\nCould I be assigned?"}
        assert ws.store.get_issue_comment(out["issue_comment_id"]).status == "published"


async def test_tool_errors_are_readable(ws: Workspace, gh) -> None:
    async with Client(server(ws, "app")) as c:
        res, text = await call(c, "read_file", project="acme_widgets", path="x.py")
        assert res.is_error and "not cloned" in text and "prepared" in text

        ws.git.clone_or_sync("acme", "widgets")
        res, text = await call(c, "read_file", project="acme_widgets", path="../../etc/passwd")
        assert res.is_error and "escapes" in text
        res, text = await call(c, "read_file", project="../x", path="a")
        assert res.is_error and "Invalid project" in text
        res, text = await call(c, "list_changed_files", pr_url=PR_URL)
        assert res.is_error and "not fetched" in text
        res, text = await call(c, "get_pr_metadata", pr_url="https://example.com/x")
        assert res.is_error and "Not a GitHub pull request URL" in text


async def test_stdio_entrypoint_lists_tools() -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        cwd=str(BACKEND_DIR),
        env={"AUTO_REVIEWER_PROFILE": "app", "PATH": "/usr/bin:/bin"},
    )
    async with Client(params) as c:
        names = {t.name for t in (await c.list_tools()).tools}
    assert "submit_review" in names and "post_review" not in names
