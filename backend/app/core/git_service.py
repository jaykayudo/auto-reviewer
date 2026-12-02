"""Git operations on cloned projects, via ``subprocess`` and plain ``git``.

Auth: the token is injected per command as an ``http.extraHeader`` through the
``GIT_CONFIG_COUNT/KEY/VALUE`` env vars, so it never appears in argv (``ps``)
and is never written to ``.git/config``.

Clones are tool-managed: local changes are discarded on every checkout.
"""

import base64
import contextvars
import os
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.core.url_parser import project_slug

DEFAULT_TIMEOUT = 600


class GitError(Exception):
    def __init__(self, args: list[str], returncode: int, stderr: str) -> None:
        super().__init__(f"git {' '.join(args)} failed ({returncode}): {stderr.strip()}")
        self.args_list = args
        self.returncode = returncode
        self.stderr = stderr


class GitCancelledError(GitError):
    """The git command was stopped because its run was cancelled."""

    def __init__(self, args: list[str]) -> None:
        super().__init__(args, -1, "cancelled")


class PathOutsideRepoError(ValueError):
    pass


# Set by a run around its git calls (see app.workflows.common.git_call). Context
# variables reach worker threads, so a blocking git command can be stopped.
_cancel_event: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "git_cancel_event", default=None
)


@contextmanager
def cancel_scope(event: threading.Event) -> Iterator[threading.Event]:
    """Git commands started inside this scope are killed once ``event`` is set."""
    token = _cancel_event.set(event)
    try:
        yield event
    finally:
        _cancel_event.reset(token)


def _kill_group(proc: subprocess.Popen) -> None:
    # git spawns helpers (git-remote-https, …); stop the whole group
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    proc.communicate()


@dataclass(frozen=True)
class SyncResult:
    path: Path
    cloned: bool
    default_branch: str


@dataclass(frozen=True)
class GrepMatch:
    path: str
    line: int
    text: str


@dataclass(frozen=True)
class LogEntry:
    sha: str
    author: str
    date: str
    subject: str


@dataclass(frozen=True)
class FileSlice:
    path: str
    start_line: int
    end_line: int
    total_lines: int
    content: str
    truncated: bool


def pr_ref(number: int) -> str:
    """Local remote-tracking ref a PR head is fetched into."""
    return f"refs/remotes/origin/pr/{number}"


class GitService:
    def __init__(self, projects_dir: Path, *, remote_base: str = "https://github.com") -> None:
        self.projects_dir = projects_dir
        self.remote_base = remote_base.rstrip("/")

    # ── plumbing ───────────────────────────────────────────────────────────────

    def project_path(self, owner: str, repo: str) -> Path:
        return self.projects_dir / project_slug(owner, repo)

    def gc(self, path: Path) -> None:
        """Compact the clone and drop unreachable objects (old PR heads)."""
        self.run(["gc", "--prune=now", "--quiet"], cwd=path, timeout=1800)

    @staticmethod
    def disk_usage(path: Path) -> int:
        total = 0
        for root, _dirs, files in os.walk(path):
            for name in files:
                fp = os.path.join(root, name)
                if not os.path.islink(fp):
                    try:
                        total += os.path.getsize(fp)
                    except OSError:
                        pass
        return total

    def cleanup_partial_clones(self) -> list[str]:
        """Remove clones interrupted by a crash or a killed server (``*.partial``)."""
        if not self.projects_dir.is_dir():
            return []
        removed = []
        for p in self.projects_dir.glob("*.partial"):
            shutil.rmtree(p, ignore_errors=True)
            removed.append(p.name)
        return removed

    def remote_url(self, owner: str, repo: str) -> str:
        return f"{self.remote_base}/{owner}/{repo}.git"

    def _env(self, token: str | None) -> dict[str, str]:
        config = {
            "core.quotePath": "false",
            "advice.detachedHead": "false",
            # Never consult credential helpers (e.g. the macOS keychain): with a bad or
            # missing token git would ask them and can block forever on a prompt.
            "credential.helper": "",
        }
        if token and self.remote_base.startswith("http"):
            basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
            config[f"http.{self.remote_base}/.extraHeader"] = f"Authorization: Basic {basic}"
        env = {
            **os.environ,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "",
            "LC_ALL": "C",
            "GIT_CONFIG_COUNT": str(len(config)),
        }
        for i, (key, value) in enumerate(config.items()):
            env[f"GIT_CONFIG_KEY_{i}"] = key
            env[f"GIT_CONFIG_VALUE_{i}"] = value
        return env

    def run(
        self,
        args: list[str],
        *,
        cwd: Path | None = None,
        token: str | None = None,
        timeout: int = DEFAULT_TIMEOUT,
        ok_codes: tuple[int, ...] = (0,),
    ) -> str:
        redact = (lambda t: t.replace(token, "***")) if token else (lambda t: t)
        cancel = _cancel_event.get()
        proc = subprocess.Popen(
            ["git", *args],
            cwd=cwd,
            env=self._env(token),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        deadline = time.monotonic() + timeout
        while True:
            try:
                # short waits so a cancel or the deadline is noticed promptly
                stdout, stderr = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    _kill_group(proc)
                    raise GitCancelledError([redact(a) for a in args]) from None
                if time.monotonic() > deadline:
                    _kill_group(proc)
                    raise GitError(
                        [redact(a) for a in args], -1, f"timed out after {timeout}s"
                    ) from None
        if proc.returncode not in ok_codes:
            raise GitError([redact(a) for a in args], proc.returncode, redact(stderr))
        return stdout

    # ── clone / sync / checkout ────────────────────────────────────────────────

    def clone_or_sync(self, owner: str, repo: str, token: str | None = None) -> SyncResult:
        path = self.project_path(owner, repo)
        cloned = False
        if not (path / ".git").is_dir():
            partial = path.with_name(path.name + ".partial")
            shutil.rmtree(partial, ignore_errors=True)
            self.projects_dir.mkdir(parents=True, exist_ok=True)
            try:
                self.run(
                    ["clone", "--no-tags", self.remote_url(owner, repo), str(partial)],
                    token=token,
                )
            except BaseException:
                shutil.rmtree(partial, ignore_errors=True)
                raise
            shutil.rmtree(path, ignore_errors=True)
            partial.rename(path)
            cloned = True
        else:
            self.run(["fetch", "origin", "--prune", "--no-tags"], cwd=path, token=token)
        return SyncResult(path, cloned, self.default_branch(path))

    def default_branch(self, path: Path) -> str:
        ref = self.run(
            ["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"], cwd=path, ok_codes=(0, 1)
        ).strip()
        if not ref:
            self.run(["remote", "set-head", "origin", "--auto"], cwd=path)
            ref = self.run(["symbolic-ref", "refs/remotes/origin/HEAD"], cwd=path).strip()
        return ref.removeprefix("refs/remotes/origin/")

    def _clean_worktree(self, path: Path) -> None:
        self.run(["reset", "--hard", "--quiet"], cwd=path)
        self.run(["clean", "-ffdq"], cwd=path)

    def fetch_branch(self, path: Path, branch: str, token: str | None = None) -> None:
        self.run(
            ["fetch", "origin", "--no-tags", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"],
            cwd=path,
            token=token,
        )

    def checkout_pr(self, path: Path, number: int, token: str | None = None) -> str:
        """Fetch ``pull/{n}/head`` into ``origin/pr/{n}`` and check out branch ``pr/{n}``.
        Returns the checked-out head SHA."""
        remote_ref = pr_ref(number)
        self.run(
            ["fetch", "origin", "--no-tags", f"+refs/pull/{number}/head:{remote_ref}"],
            cwd=path,
            token=token,
        )
        self._clean_worktree(path)
        self.run(["checkout", "--force", "-B", f"pr/{number}", remote_ref], cwd=path)
        return self.head_sha(path)

    def checkout_default_branch(self, path: Path, token: str | None = None) -> str:
        branch = self.default_branch(path)
        self.fetch_branch(path, branch, token)
        self._clean_worktree(path)
        self.run(["checkout", "--force", "-B", branch, f"origin/{branch}"], cwd=path)
        return branch

    def head_sha(self, path: Path) -> str:
        return self.run(["rev-parse", "HEAD"], cwd=path).strip()

    def ref_sha(self, path: Path, ref: str) -> str | None:
        """SHA a ref points to, or None if the ref doesn't exist."""
        out = self.run(["rev-parse", "--verify", "--quiet", ref], cwd=path, ok_codes=(0, 1))
        return out.strip() or None

    # ── diff ───────────────────────────────────────────────────────────────────

    def diff(self, path: Path, base: str, head: str = "HEAD", context: int = 3) -> str:
        """Unified diff of ``head`` against its merge base with ``base`` (three-dot)."""
        return self.run(
            [
                "diff",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                "-M",
                f"-U{context}",
                f"{base}...{head}",
            ],
            cwd=path,
        )

    def pr_diff(self, path: Path, base_branch: str, number: int, token: str | None = None) -> str:
        """Fetch the latest base branch, then diff the fetched PR ref against it."""
        self.fetch_branch(path, base_branch, token)
        return self.local_pr_diff(path, base_branch, number)

    def local_pr_diff(self, path: Path, base_branch: str, number: int) -> str:
        """Diff using refs already present locally (no network)."""
        return self.diff(path, f"origin/{base_branch}", pr_ref(number))

    # ── read-only repo inspection ──────────────────────────────────────────────

    def resolve_in_repo(self, path: Path, rel: str) -> Path:
        root = path.resolve()
        target = (root / rel).resolve()
        if target != root and root not in target.parents:
            raise PathOutsideRepoError(f"Path escapes the repository: {rel!r}")
        if ".git" in target.relative_to(root).parts:
            raise PathOutsideRepoError("Access to .git is not allowed")
        return target

    def read_file(
        self,
        path: Path,
        rel: str,
        start_line: int | None = None,
        end_line: int | None = None,
        max_chars: int = 60_000,
    ) -> FileSlice:
        target = self.resolve_in_repo(path, rel)
        if not target.is_file():
            raise FileNotFoundError(rel)
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, start_line or 1)
        end = min(len(lines), end_line or len(lines))
        content, truncated, last = [], False, start - 1
        size = 0
        for i in range(start - 1, end):
            size += len(lines[i]) + 1
            if size > max_chars:
                truncated = True
                break
            content.append(lines[i])
            last = i + 1
        return FileSlice(rel, start, last, len(lines), "\n".join(content), truncated)

    def ls_files(self, path: Path, subpath: str = ".", max_depth: int | None = None) -> list[str]:
        self.resolve_in_repo(path, subpath)
        out = self.run(["ls-files", "--", subpath], cwd=path)
        files = [line for line in out.splitlines() if line]
        if max_depth is None:
            return files
        base_depth = 0 if subpath in (".", "") else len(Path(subpath).parts)
        result: set[str] = set()
        for f in files:
            parts = Path(f).parts
            if len(parts) - base_depth <= max_depth:
                result.add(f)
            else:
                result.add(str(Path(*parts[: base_depth + max_depth])) + "/")
        return sorted(result)

    def grep(
        self, path: Path, pattern: str, glob: str | None = None, max_results: int = 50
    ) -> list[GrepMatch]:
        """``git grep`` with a POSIX extended regex (no ``\\w``/``\\d``; use ``[a-z_]``)."""
        args = ["grep", "-n", "-I", "-E", "--no-color", "-e", pattern]
        if glob:
            args += ["--", glob]
        out = self.run(args, cwd=path, ok_codes=(0, 1))
        matches: list[GrepMatch] = []
        for line in out.splitlines():
            file, _, rest = line.partition(":")
            num, _, text = rest.partition(":")
            if num.isdigit():
                matches.append(GrepMatch(file, int(num), text))
            if len(matches) >= max_results:
                break
        return matches

    def log(self, path: Path, file: str | None = None, n: int = 20) -> list[LogEntry]:
        args = ["log", f"-n{n}", "--format=%H%x1f%an%x1f%aI%x1f%s"]
        if file:
            self.resolve_in_repo(path, file)
            args += ["--", file]
        out = self.run(args, cwd=path)
        return [LogEntry(*line.split("\x1f", 3)) for line in out.splitlines() if line]
