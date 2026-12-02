import base64
from pathlib import Path

import pytest

from app.core.diff_parser import parse_diff
from app.core.git_service import GitError, GitService, PathOutsideRepoError
from tests.conftest import FakeRemote, git


def test_clone_then_sync(git_service: GitService, fake_remote: FakeRemote) -> None:
    first = git_service.clone_or_sync("acme", "widgets")
    assert first.cloned
    assert first.path == git_service.projects_dir / "acme_widgets"
    assert first.default_branch == "main"
    assert (first.path / "README.md").exists()
    assert not first.path.with_name("acme_widgets.partial").exists()

    second = git_service.clone_or_sync("acme", "widgets")
    assert not second.cloned
    assert second.default_branch == "main"


def test_failed_clone_leaves_nothing_behind(git_service: GitService) -> None:
    with pytest.raises(GitError):
        git_service.clone_or_sync("acme", "does-not-exist")
    assert list(git_service.projects_dir.iterdir()) == []


def test_checkout_pr_and_diff(git_service: GitService, fake_remote: FakeRemote) -> None:
    path = git_service.clone_or_sync("acme", "widgets").path
    sha = git_service.checkout_pr(path, 7)
    assert sha == fake_remote.pr_head_sha
    assert git(path, "branch", "--show-current") == "pr/7"
    assert (path / "src" / "util.py").exists()

    parsed = parse_diff(git_service.pr_diff(path, "main", 7))
    assert {f.path: f.status for f in parsed.files} == {
        "src/app.py": "modified",
        "src/util.py": "added",
    }
    assert parsed.validate_anchor("src/app.py", 2) is None  # "+import sys"


def test_checkout_discards_local_changes(git_service: GitService) -> None:
    path = git_service.clone_or_sync("acme", "widgets").path
    git_service.checkout_pr(path, 7)
    (path / "README.md").write_text("dirty\n")
    (path / "untracked.txt").write_text("junk\n")

    # re-checkout the same PR while it is the current branch
    git_service.checkout_pr(path, 7)
    assert (path / "README.md").read_text() == "# Widgets\n"
    assert not (path / "untracked.txt").exists()

    assert git_service.checkout_default_branch(path) == "main"
    assert not (path / "src" / "util.py").exists()
    assert git(path, "branch", "--show-current") == "main"


def test_checkout_pr_picks_up_new_commits(git_service: GitService, fake_remote: FakeRemote) -> None:
    path = git_service.clone_or_sync("acme", "widgets").path
    git_service.checkout_pr(path, 7)

    bare = fake_remote.base / "acme" / "widgets.git"
    work = fake_remote.work
    git(work, "checkout", "-q", fake_remote.pr_head_sha)
    (work / "NEW.md").write_text("new\n")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "more")
    new_sha = git(work, "rev-parse", "HEAD")
    git(work, "push", "-q", str(bare), f"{new_sha}:refs/pull/7/head", "--force")

    assert git_service.checkout_pr(path, 7) == new_sha


def test_read_only_inspection(git_service: GitService) -> None:
    path = git_service.clone_or_sync("acme", "widgets").path
    git_service.checkout_pr(path, 7)

    sl = git_service.read_file(path, "src/app.py", start_line=2, end_line=3)
    assert (sl.start_line, sl.end_line, sl.total_lines) == (2, 3, 6)
    assert sl.content == "import sys\n"
    assert not sl.truncated
    assert git_service.read_file(path, "src/app.py", max_chars=12).truncated

    assert git_service.ls_files(path) == ["README.md", "src/app.py", "src/util.py"]
    assert git_service.ls_files(path, max_depth=1) == ["README.md", "src/"]
    assert git_service.ls_files(path, "src") == ["src/app.py", "src/util.py"]

    matches = git_service.grep(path, r"def [a-z_]+\(")
    assert {(m.path, m.line) for m in matches} == {("src/app.py", 5), ("src/util.py", 1)}
    assert git_service.grep(path, "nothing-matches-this") == []
    assert len(git_service.grep(path, "def", glob="src/util.py")) == 1

    log = git_service.log(path)
    assert [e.subject for e in log] == ["feature", "initial"]
    assert [e.subject for e in git_service.log(path, "README.md")] == ["initial"]


@pytest.mark.parametrize("rel", ["../outside.txt", "/etc/passwd", ".git/config", "src/../../x"])
def test_path_confinement(git_service: GitService, rel: str) -> None:
    path = git_service.clone_or_sync("acme", "widgets").path
    with pytest.raises(PathOutsideRepoError):
        git_service.read_file(path, rel)


def test_read_missing_file(git_service: GitService) -> None:
    path = git_service.clone_or_sync("acme", "widgets").path
    with pytest.raises(FileNotFoundError):
        git_service.read_file(path, "nope.txt")


def test_token_goes_to_env_not_argv(tmp_path: Path) -> None:
    svc = GitService(tmp_path)
    env = svc._env("s3cret")
    keys = {env[f"GIT_CONFIG_KEY_{i}"]: i for i in range(int(env["GIT_CONFIG_COUNT"]))}
    idx = keys["http.https://github.com/.extraHeader"]
    expected = base64.b64encode(b"x-access-token:s3cret").decode()
    assert env[f"GIT_CONFIG_VALUE_{idx}"] == f"Authorization: Basic {expected}"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env[f"GIT_CONFIG_VALUE_{keys['credential.helper']}"] == ""  # no keychain prompts
    assert "http.https://github.com/.extraHeader" not in svc._env(None).values()


def test_git_error_redacts_token(tmp_path: Path) -> None:
    svc = GitService(tmp_path)
    with pytest.raises(GitError) as exc:
        svc.run(["rev-parse", "s3cret-token"], cwd=tmp_path, token="s3cret-token")
    assert "s3cret-token" not in str(exc.value)


def test_auth_failure_fails_fast_instead_of_prompting(tmp_path: Path) -> None:
    """A rejected token must fail at once, not wait on a credential helper or prompt."""
    import http.server
    import threading
    import time

    class Unauthorized(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="GitHub"')
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Unauthorized)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        svc = GitService(
            tmp_path / "projects", remote_base=f"http://127.0.0.1:{server.server_port}"
        )
        started = time.monotonic()
        with pytest.raises(GitError):
            svc.clone_or_sync("acme", "private-repo", token="bad-token")
        assert time.monotonic() - started < 15
    finally:
        server.shutdown()


async def test_cancelling_a_run_kills_a_hanging_clone(tmp_path: Path) -> None:
    """Cancel during clone: the await returns at once, git dies, the partial clone goes."""
    import asyncio
    import socket
    import subprocess as sp
    import threading

    from app.workflows.common import git_call

    # a "server" that accepts connections and never answers
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    held: list[socket.socket] = []

    def accept_forever() -> None:
        try:
            while True:
                held.append(listener.accept()[0])
        except OSError:  # listener closed at the end of the test
            pass

    threading.Thread(target=accept_forever, daemon=True).start()

    svc = GitService(
        tmp_path / "projects", remote_base=f"http://127.0.0.1:{listener.getsockname()[1]}"
    )
    task = asyncio.create_task(git_call(svc.clone_or_sync, "acme", "slow"))
    await asyncio.sleep(1.0)  # git is now blocked on the server
    task.cancel()
    loop = asyncio.get_running_loop()
    started = loop.time()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert loop.time() - started < 1

    partial = tmp_path / "projects" / "acme_slow.partial"
    for _ in range(50):  # the abandoned worker thread finishes its cleanup shortly after
        alive = sp.run(["pgrep", "-f", str(partial)], capture_output=True).stdout.strip()  # noqa: ASYNC221
        if not alive and not partial.exists():
            break
        await asyncio.sleep(0.1)
    assert not alive, "git kept running after the run was cancelled"
    assert not partial.exists()
    listener.close()


def test_cleanup_partial_clones(tmp_path: Path) -> None:
    svc = GitService(tmp_path / "projects")
    assert svc.cleanup_partial_clones() == []
    (tmp_path / "projects" / "a_b.partial" / "x").mkdir(parents=True)
    (tmp_path / "projects" / "a_c").mkdir()
    assert svc.cleanup_partial_clones() == ["a_b.partial"]
    assert [p.name for p in (tmp_path / "projects").iterdir()] == ["a_c"]
