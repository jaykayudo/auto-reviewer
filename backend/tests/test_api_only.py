"""API-only review mode: no clone, everything read through the GitHub API."""

import json

import httpx
import pytest
import respx

from app.core.diff_parser import parse_diff
from app.core.git_service import PathOutsideRepoError
from app.core.remote_repo import RemoteRepo, RemoteTarget, diff_from_pull_files
from app.core.review_files import load_review
from app.core.workspace import Workspace
from app.runs.events import Emitter
from app.workflows.review_workflow import run_review
from tests.conftest import API, PR_URL, FakeRemote, git
from tests.test_workflows import REVIEW, Recorder, runner


@pytest.fixture
def api_repo(gh: respx.Router, fake_remote: FakeRemote) -> RemoteTarget:
    """Serve the fake repo's content the way GitHub's API would."""
    work, head, base = fake_remote.work, fake_remote.pr_head_sha, fake_remote.main_sha
    diff = git(work, "diff", "--no-color", "-M", f"{base}...{head}") + "\n"
    gh.get(f"{API}/repos/acme/widgets/compare/main...{head}", name="compare").mock(
        return_value=httpx.Response(200, text=diff)
    )

    def contents(request: httpx.Request, path: str) -> httpx.Response:
        try:
            return httpx.Response(200, text=git(work, "show", f"{head}:{path}") + "\n")
        except Exception:
            return httpx.Response(404, json={"message": "Not Found"})

    gh.get(url__regex=rf"{API}/repos/acme/widgets/contents/(?P<path>[^?]+)").mock(
        side_effect=contents
    )
    tree = [
        {"path": p, "type": "blob"} for p in git(work, "ls-tree", "-r", "--name-only", head).split()
    ]
    gh.get(f"{API}/repos/acme/widgets/git/trees/{head}").mock(
        return_value=httpx.Response(200, json={"tree": tree, "truncated": False})
    )
    gh.get(f"{API}/repos/acme/widgets/commits").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "sha": head,
                    "commit": {"author": {"name": "T", "date": "d"}, "message": "feature\n\nbody"},
                }
            ],
        )
    )
    return RemoteTarget("acme", "widgets", 7, head, "main")


def test_diff_from_pull_files() -> None:
    files = [
        {"filename": "a.py", "status": "modified", "patch": "@@ -1 +1 @@\n-x\n+y"},
        {"filename": "new.py", "status": "added", "patch": "@@ -0,0 +1 @@\n+hi"},
        {"filename": "gone.py", "status": "removed", "patch": "@@ -1 +0,0 @@\n-bye"},
        {"filename": "b.py", "previous_filename": "old_b.py", "status": "renamed", "changes": 0},
        {"filename": "img.png", "status": "modified", "changes": 2},  # binary: no patch
    ]
    parsed = parse_diff(diff_from_pull_files(files))
    assert {f.path: f.status for f in parsed.files} == {
        "a.py": "modified",
        "new.py": "added",
        "gone.py": "deleted",
        "b.py": "renamed",
        "img.png": "modified",
    }
    assert parsed.get("img.png").is_binary
    assert parsed.validate_anchor("a.py", 1) is None


async def test_remote_repo_reads(ws: Workspace, api_repo: RemoteTarget, gh: respx.Router) -> None:
    repo = RemoteRepo(api_repo, "tok")
    parsed = parse_diff(await repo.diff_text())
    assert {f.path for f in parsed.files} == {"src/app.py", "src/util.py"}

    sl = await repo.read_file("src/app.py", 2, 2)
    assert sl.content == "import sys" and sl.total_lines == 6
    with pytest.raises(FileNotFoundError):
        await repo.read_file("nope.py")
    with pytest.raises(PathOutsideRepoError):
        await repo.read_file("../secret")

    assert await repo.list_files() == ["README.md", "src/app.py", "src/util.py"]
    assert await repo.list_files(".", 1) == ["README.md", "src/"]
    assert [e.subject for e in await repo.log()] == ["feature"]
    with pytest.raises(PermissionError, match="needs a token"):
        await RemoteRepo(api_repo, None).search("helper")


async def test_too_large_diff_falls_back_to_file_patches(api_repo: RemoteTarget, gh) -> None:
    gh["compare"].mock(return_value=httpx.Response(406, json={"message": "diff too large"}))
    gh.get(f"{API}/repos/acme/widgets/pulls/7/files").mock(
        return_value=httpx.Response(
            200, json=[{"filename": "src/util.py", "status": "added", "patch": "@@ -0,0 +1 @@\n+x"}]
        )
    )
    parsed = parse_diff(await RemoteRepo(api_repo, "tok").diff_text())
    assert [f.path for f in parsed.files] == ["src/util.py"]


async def test_api_only_review_never_clones(ws: Workspace, api_repo: RemoteTarget, gh) -> None:
    steps = [
        ("tool", ("read_file", {"project": "acme_widgets", "path": "src/app.py"})),
        ("tool", ("list_files", {"project": "acme_widgets"})),
        ("tool", ("submit_review", REVIEW)),
        ("text", "done"),
    ]
    r = runner(ws, steps)
    seen: list[str] = []
    original = r.run

    async def spy(task, emit):
        seen.append(task.user_prompt)
        assert task.remote == api_repo and not any(task.project_path.iterdir())
        return await original(task, emit)

    r.run = spy  # type: ignore[method-assign]
    rec = Recorder()
    entry = await run_review(
        ws,
        run_id="run_api",
        pr_url=PR_URL,
        account="bob",
        emit=Emitter("run_api", rec),
        runner=r,
        api_only=True,
    )
    assert [d["step"] for d in rec.of("step.completed")] == [
        "metadata",
        "agent_setup",
        "diff",
        "agent",
    ]
    assert not (ws.projects_dir / "acme_widgets").exists(), "API-only mode must not clone"
    assert not (ws.store.path.parent / "remote" / "run_api").exists()  # scratch removed
    results = rec.of("tool.result")
    assert all(r["ok"] for r in results), results
    assert "import sys" in results[0]["preview"]
    assert "No local copy" in seen[0]
    doc = load_review(ws.abs(entry.file))
    assert doc.api_only is True and doc.pr.head_sha == api_repo.head_sha


async def test_api_only_through_http(ws: Workspace, api_repo: RemoteTarget, gh) -> None:
    from tests.test_api import make_client, wait_run
    from tests.test_workflows import scripted

    client, _ = make_client(ws, scripted([("tool", ("submit_review", REVIEW)), ("text", "ok")]))
    async with client:
        res = await client.post("/api/reviews", json={"url": PR_URL, "api_only": True})
        info = await wait_run(client, res.json()["run_id"])
        assert info["status"] == "completed", info
        detail = (await client.get(f"/api/reviews/{info['result_id']}")).json()
        assert detail["document"]["api_only"] is True
        snips = (await client.get(f"/api/reviews/{info['result_id']}/snippets")).json()
        assert snips["available"] is True  # from the compare API: there's no clone
        assert json.dumps(snips).count("def helper") == 1
    assert not (ws.projects_dir / "acme_widgets").exists()
