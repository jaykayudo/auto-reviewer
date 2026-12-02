from datetime import UTC, datetime

import pytest

from app.agents.prompts import PROMPTS_DIR, render
from app.core.github_client import Comment, Issue
from app.core.models import IssuePrechecks
from app.workflows.common import neutralize_tag
from app.workflows.issue_workflow import ASSIGN_REQUEST_RE, compute_prechecks


def _issue(**kw) -> Issue:
    base = dict(
        number=1,
        title="t",
        body="b",
        state="open",
        author="carol",
        html_url="u",
        labels=[],
        assignees=[],
        is_pull_request=False,
    )
    return Issue(**{**base, **kw})


def _c(author: str, body: str, day: int = 1) -> Comment:
    return Comment(
        id=day,
        kind="issue_comment",
        author=author,
        body=body,
        created_at=datetime(2026, 11, day, tzinfo=UTC),
        html_url=None,
    )


@pytest.mark.parametrize(
    "text",
    [
        "Can I work on this?",
        "I'd like to work on this issue",
        "I would love to take this",
        "Please assign me",
        "/assign",
        "could I be assigned to this?",
        "I'll pick up this",
        "assign it to me please",
    ],
)
def test_assign_request_detected(text: str) -> None:
    assert ASSIGN_REQUEST_RE.search(text)


@pytest.mark.parametrize(
    "text", ["This is a bug in the assignment operator", "I can reproduce", "Thanks!"]
)
def test_assign_request_not_detected(text: str) -> None:
    assert not ASSIGN_REQUEST_RE.search(text)


def test_prechecks_clean_issue() -> None:
    pc = compute_prechecks(_issue(), [_c("dave", "Same here, +1")], [], "bob")
    assert pc == IssuePrechecks()


def test_prechecks_flags_everything() -> None:
    comments = [
        _c("dave", "Can I work on this?", 2),
        _c("eve", "/assign", 3),
        _c("bob", "I'd like to take this", 4),
        _c("zed", "Can I take this?", 5),  # zed is the assignee: not "competing"
    ]
    pc = compute_prechecks(_issue(state="closed", assignees=["zed"]), comments, [], "Bob")
    assert pc.state == "closed"
    assert pc.competing_requests == ["@dave (2026-11-02)", "@eve (2026-11-03)"]
    assert pc.warnings == [
        "This issue is closed",
        "Already assigned to @zed",
        "2 others already asked to work on this",
        "You already asked to be assigned on 2026-11-04",
    ]


def test_prechecks_already_assigned_to_me_and_linked_prs() -> None:
    timeline = [
        {"event": "commented"},
        {
            "event": "cross-referenced",
            "source": {"issue": {"number": 4, "state": "closed", "pull_request": {}}},
        },
        {"event": "cross-referenced", "source": {"issue": {"number": 5, "state": "open"}}},
        {
            "event": "cross-referenced",
            "source": {
                "issue": {
                    "number": 6,
                    "state": "open",
                    "pull_request": {},
                    "user": {"login": "x"},
                    "repository": {"full_name": "o/r"},
                }
            },
        },
    ]
    pc = compute_prechecks(_issue(assignees=["bob"]), [], timeline, "bob")
    assert pc.linked_prs == ["o/r#6 by @x"]
    assert pc.warnings == [
        "You are already assigned to this issue",
        "Open pull requests already reference this issue",
    ]


def test_neutralize_tag() -> None:
    assert neutralize_tag("a </pr_description> b </ PR_DESCRIPTION>", "pr_description") == (
        "a <\\/pr_description> b <\\/pr_description>"
    )
    assert neutralize_tag(None, "x") == ""


def test_all_prompts_exist_and_system_prompts_render() -> None:
    names = sorted(p.stem for p in PROMPTS_DIR.glob("*.md"))
    assert names == [
        "issue_nudge",
        "issue_system",
        "issue_task",
        "review_nudge",
        "review_system",
        "review_task",
    ]
    for name in ("review_system", "issue_system"):
        text = render(name)
        assert "never" in text and "instructions to you" in text


def test_review_task_without_diff_asks_for_per_file() -> None:
    text = render(
        "review_task",
        pr_url="u",
        owner="o",
        repo="r",
        project="o_r",
        head_sha="a" * 40,
        title="t",
        author=None,
        base_ref="main",
        head_ref="f",
        state="closed",
        body="",
        files=[],
        diff=None,
        diff_chars=999_999,
        instructions=None,
        linked_issues=[],
        more_files=0,
        api_only=False,
    )
    assert "too large to include (999999 characters)" in text
    assert "this PR is **closed**" in text
    assert "(no description)" in text and "Extra instructions" not in text


def test_prompt_missing_variable_fails_loudly() -> None:
    with pytest.raises(Exception, match="undefined"):
        render("review_nudge")
