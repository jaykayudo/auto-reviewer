"""Phase 9 edge cases: readable failures, merged PRs, huge PRs, rate limits."""

from datetime import UTC, datetime

import httpx
import pytest
import respx

from app.core.git_service import GitError
from app.core.github_client import GitHubClient, GitHubError
from app.core.workspace import Workspace
from app.runs.events import Emitter
from app.workflows.common import WorkflowError, explain_git_error, explain_github_error
from app.workflows.review_workflow import run_review
from tests.conftest import API, PR_URL
from tests.test_workflows import REVIEW, Recorder, runner


def test_explain_github_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.core.accounts._env", lambda: {})
    nf = explain_github_error(GitHubError(404, "Not Found"), "o/r#1", "bob")
    assert (
        str(nf)
        == "GitHub can't find o/r#1. If it's private, check that @bob's token can access it."
    )
    assert "add a GitHub account" in str(explain_github_error(GitHubError(404, "x"), "o/r#1", None))
    assert "bob_API_KEY" in str(
        explain_github_error(GitHubError(401, "Bad credentials"), "o/r", "bob")
    )
    reset = datetime(2026, 12, 2, 14, 5, tzinfo=UTC)
    rl = explain_github_error(
        GitHubError(403, "rate", rate_limited=True, reset_at=reset), "x", None
    )
    assert "resets at 14:05 UTC" in str(rl) and "Adding a GitHub account" in str(rl)


def test_explain_git_errors() -> None:
    auth = GitError(["clone"], 128, "fatal: could not read Username for 'https://github.com'")
    assert "couldn't access o/r" in str(explain_git_error(auth, "o/r", "bob"))
    other = GitError(["clone"], 128, "fatal: disk full")
    assert str(explain_git_error(other, "o/r", "bob")) == "git failed: fatal: disk full"


@respx.mock
async def test_rate_limit_reset_is_parsed() -> None:
    respx.get(f"{API}/repos/o/r/pulls/1").mock(
        return_value=httpx.Response(
            403,
            json={"message": "API rate limit exceeded"},
            headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1796220300"},
        )
    )
    async with GitHubClient(None) as gh:
        with pytest.raises(GitHubError) as e:
            await gh.get_pull("o", "r", 1)
    assert e.value.rate_limited and e.value.reset_at == datetime.fromtimestamp(1796220300, UTC)


async def test_missing_pr_gives_actionable_message(ws: Workspace, gh: respx.Router) -> None:
    gh.get(f"{API}/repos/acme/widgets/pulls/99").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    rec = Recorder()
    with pytest.raises(WorkflowError, match="can't find acme/widgets#99. If it's private"):
        await run_review(
            ws,
            run_id="r",
            pr_url="https://github.com/acme/widgets/pull/99",
            account="bob",
            emit=Emitter("r", rec),
            runner=runner(ws, [("text", "x")]),
        )
    assert "@bob's token" in rec.of("run.failed")[0]["error"]


async def test_merged_pr_is_reviewed_with_a_notice(ws: Workspace, gh: respx.Router) -> None:
    original = await _get(f"{API}/repos/acme/widgets/pulls/7")  # served by the gh mock
    merged = {**original, "state": "closed", "merged": True}
    gh.get(f"{API}/repos/acme/widgets/pulls/7").mock(return_value=httpx.Response(200, json=merged))
    rec = Recorder()
    entry = await run_review(
        ws,
        run_id="run_m",
        pr_url=PR_URL,
        account="bob",
        emit=Emitter("run_m", rec),
        runner=runner(ws, [("tool", ("submit_review", REVIEW)), ("text", "ok")]),
    )
    assert any("is merged" in d["text"] for d in rec.of("notice"))
    from app.core.review_files import load_review

    assert load_review(ws.abs(entry.file)).pr.state == "merged"


async def _get(url: str) -> dict:
    async with httpx.AsyncClient() as c:
        return (await c.get(url)).json()


async def test_huge_pr_file_list_is_capped(ws: Workspace, gh: respx.Router, monkeypatch) -> None:
    import app.workflows.review_workflow as rw

    monkeypatch.setattr(rw, "MAX_PROMPT_FILES", 1)
    seen: list[str] = []
    r = runner(ws, [("tool", ("submit_review", REVIEW)), ("text", "ok")])
    original = r.run

    async def spy(task, emit):
        seen.append(task.user_prompt)
        return await original(task, emit)

    r.run = spy  # type: ignore[method-assign]
    await run_review(
        ws,
        run_id="run_h",
        pr_url=PR_URL,
        account="bob",
        emit=Emitter("run_h", Recorder()),
        runner=r,
    )
    assert "… and 1 more files: call `list_changed_files`" in seen[0]
