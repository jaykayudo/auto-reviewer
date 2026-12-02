"""End-to-end smoke test against real GitHub (Phase 1 exit criterion).

Opt-in: ``RUN_NETWORK_TESTS=1 uv run pytest tests/test_network_smoke.py -s``.
Override the PR with ``SMOKE_PR_URL``. Uses no token (public repo, anonymous API).
"""

import os
from pathlib import Path

import pytest

from app.core.diff_parser import parse_diff
from app.core.git_service import GitService
from app.core.github_client import GitHubClient
from app.core.models import DEFAULT_DIFF_EXCLUDE_GLOBS
from app.core.url_parser import parse_pr_url

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_NETWORK_TESTS") != "1", reason="set RUN_NETWORK_TESTS=1"
)

PR_URL = os.environ.get("SMOKE_PR_URL", "https://github.com/octocat/Hello-World/pull/1")


async def test_clone_checkout_and_annotated_diff(tmp_path: Path) -> None:
    ref = parse_pr_url(PR_URL)
    async with GitHubClient(None) as gh:
        pr = await gh.get_pull(ref.owner, ref.repo, ref.number)

    git = GitService(tmp_path / "projects")
    sync = git.clone_or_sync(ref.owner, ref.repo)
    assert sync.cloned and sync.path.name == ref.slug

    head = git.checkout_pr(sync.path, ref.number)
    assert head == pr.head_sha

    parsed = parse_diff(git.pr_diff(sync.path, pr.base_ref, ref.number), DEFAULT_DIFF_EXCLUDE_GLOBS)
    assert parsed.files, "expected a non-empty diff"

    print(f"\n{pr.title!r} by {pr.author} — {pr.base_ref} <- {pr.head_ref} @ {head[:10]}")
    print(parsed.annotated()[:4000])

    assert not git.clone_or_sync(ref.owner, ref.repo).cloned  # second run syncs
