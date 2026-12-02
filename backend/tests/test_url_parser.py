import pytest

from app.core.url_parser import (
    InvalidGitHubURL,
    parse_issue_url,
    parse_pr_url,
    parse_repo_url,
    project_slug,
)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/vercel/next.js/pull/1234",
        "https://github.com/vercel/next.js/pull/1234/",
        "https://github.com/vercel/next.js/pull/1234/files",
        "https://github.com/vercel/next.js/pull/1234/files?w=1#diff-abc",
        "http://www.github.com/vercel/next.js/pull/1234",
        "github.com/vercel/next.js/pull/1234",
        "  https://github.com/vercel/next.js/pull/1234  ",
    ],
)
def test_parse_pr_url(url: str) -> None:
    ref = parse_pr_url(url)
    assert (ref.owner, ref.repo, ref.number) == ("vercel", "next.js", 1234)
    assert ref.slug == "vercel_next.js"
    assert ref.url == "https://github.com/vercel/next.js/pull/1234"


def test_parse_issue_url() -> None:
    ref = parse_issue_url("https://github.com/my-org/my_repo/issues/42#issuecomment-1")
    assert (ref.owner, ref.repo, ref.number) == ("my-org", "my_repo", 42)
    assert ref.url == "https://github.com/my-org/my_repo/issues/42"


@pytest.mark.parametrize(
    "url",
    [
        "https://gitlab.com/a/b/pull/1",
        "https://github.com/a/b/issues/1",
        "https://github.com/a/b/pull/abc",
        "https://github.com/a/b",
        "not a url",
    ],
)
def test_parse_pr_url_rejects(url: str) -> None:
    with pytest.raises(InvalidGitHubURL):
        parse_pr_url(url)


def test_issue_url_rejects_pr() -> None:
    with pytest.raises(InvalidGitHubURL):
        parse_issue_url("https://github.com/a/b/pull/1")


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/acme/widgets",
        "https://github.com/acme/widgets/",
        "https://github.com/acme/widgets.git",
        "https://github.com/acme/widgets/pull/3",
        "https://github.com/acme/widgets/issues/3",
    ],
)
def test_parse_repo_url(url: str) -> None:
    ref = parse_repo_url(url)
    assert (ref.owner, ref.repo) == ("acme", "widgets")


def test_project_slug() -> None:
    assert project_slug("vercel", "next.js") == "vercel_next.js"
