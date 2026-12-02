import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from app.core.git_service import GitService
from app.core.store import Store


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
