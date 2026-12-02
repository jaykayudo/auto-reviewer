import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import respx

from app.core.git_service import GitService
from app.core.store import Store
from app.core.workspace import Workspace


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@dataclass
class FakeRemote:
    """A bare repo laid out like GitHub: ``{base}/{owner}/{repo}.git`` with a
    ``refs/pull/7/head`` ref, plus the working copy used to build it."""

    base: Path
    owner: str
    repo: str
    work: Path
    pr_number: int
    pr_head_sha: str
    main_sha: str


@pytest.fixture
def fake_remote(tmp_path: Path) -> FakeRemote:
    work = tmp_path / "upstream"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    (work / "src").mkdir()
    (work / "src" / "app.py").write_text(
        "import os\n\n\ndef greet(name):\n    return 'hi ' + name\n"
    )
    (work / "README.md").write_text("# Widgets\n")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "initial")
    main_sha = git(work, "rev-parse", "HEAD")

    git(work, "checkout", "-q", "-b", "feature")
    (work / "src" / "app.py").write_text(
        "import os\nimport sys\n\n\ndef greet(name):\n    return f'hello {name}'\n"
    )
    (work / "src" / "util.py").write_text("def helper():\n    return 42\n")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "feature")
    pr_head_sha = git(work, "rev-parse", "HEAD")
    git(work, "checkout", "-q", "main")

    base = tmp_path / "remotes"
    bare = base / "acme" / "widgets.git"
    bare.parent.mkdir(parents=True)
    git(tmp_path, "clone", "-q", "--bare", str(work), str(bare))
    git(bare, "update-ref", "refs/pull/7/head", pr_head_sha)
    git(bare, "branch", "-D", "feature")  # PR head only reachable via refs/pull/*
    return FakeRemote(base, "acme", "widgets", work, 7, pr_head_sha, main_sha)


@pytest.fixture
def git_service(tmp_path: Path, fake_remote: FakeRemote) -> GitService:
    return GitService(tmp_path / "projects", remote_base=str(fake_remote.base))


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "data" / "data.json")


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
def gh(fake_remote: FakeRemote, monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Router]:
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
        router.get(f"{API}/repos/acme/widgets/issues/3/comments", name="issue_comments").mock(
            return_value=httpx.Response(200, json=[])
        )
        router.get(f"{API}/repos/acme/widgets/issues/3/timeline", name="timeline").mock(
            return_value=httpx.Response(200, json=[])
        )
        router.post(f"{API}/graphql", name="graphql").mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "repository": {"pullRequest": {"closingIssuesReferences": {"nodes": []}}}
                    }
                },
            )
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
