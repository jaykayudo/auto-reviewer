import json
import sys

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from app.config import BACKEND_DIR
from app.core.drafts import DraftLockedError
from app.core.issue_files import load_issue_comment
from app.core.publishing import publish_issue_comment, publish_review
from app.core.review_files import load_review
from app.core.workspace import Workspace
from app.mcp_server.context import ServerContext
from app.mcp_server.server import create_server
from tests.conftest import ISSUE_URL, PR_URL, FakeRemote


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

    addon_only = {"clone_or_sync_repo", "checkout_pr", "checkout_default_branch"}
    assert not app_tools & addon_only
    assert {"submit_review", "get_pr_diff", "read_file"} <= app_tools
    assert addon_tools - app_tools == addon_only
    # no tool in any profile can post to GitHub
    for name in app_tools | addon_tools:
        assert not any(w in name for w in ("post", "publish", "create_review", "comment_on"))


async def test_mcp_github_client_is_read_only(ws: Workspace) -> None:
    from app.core.github_client import ReadOnlyClientError

    ctx = ServerContext(ws=ws, profile="addon", fixed_account="bob")
    async with ctx.github() as gh:
        with pytest.raises(ReadOnlyClientError):
            await gh.create_review(
                "o", "r", 1, commit_id="x", event="COMMENT", body="b", comments=[]
            )
        with pytest.raises(ReadOnlyClientError):
            await gh.create_issue_comment("o", "r", 1, "hi")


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

    # publishing is not an MCP tool; the user does it through the app (same core code)
    await publish_review(ws, out["review_id"], "COMMENT", "ghp_bob")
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

    with pytest.raises(DraftLockedError):
        await publish_review(ws, out["review_id"], "COMMENT", "ghp_bob")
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

    res = await publish_issue_comment(ws, out["issue_comment_id"], "ghp_bob")
    assert res.published.html_url == f"{ISSUE_URL}#c77"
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
    assert "submit_review" in names and not any("post" in n for n in names)


async def test_single_line_range_is_normalized(ws: Workspace, gh) -> None:
    review = json.loads(json.dumps(GOOD_REVIEW))
    review["files"][1]["comments"][0]["start_line"] = 1  # same as line: not a real range
    async with Client(server(ws)) as c:
        await call(c, "checkout_pr", pr_url=PR_URL)
        res, _ = await call(c, "submit_review", **review)
    assert not res.is_error
    doc = load_review(ws.abs(ws.store.get_review(data(res)["review_id"]).file))
    assert doc.files[1].comments[0].start_line is None
