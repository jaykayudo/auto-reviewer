from datetime import UTC, datetime
from pathlib import Path

from app.core.issue_files import issue_file_path, load_issue_comment, save_issue_comment
from app.core.models import (
    FileReview,
    GeneralReview,
    InlineComment,
    IssueCommentDocument,
    IssuePrechecks,
    PRInfo,
    ReviewDocument,
)
from app.core.review_files import load_review, review_file_path, save_review
from app.core.utils import filename_timestamp

TS = datetime(2026, 12, 2, 4, 50, 12, tzinfo=UTC)


def test_filename_timestamp() -> None:
    assert filename_timestamp(TS) == "20261202T045012Z"


def test_review_roundtrip(tmp_path: Path) -> None:
    path = review_file_path(tmp_path, "acme_widgets", 7, TS)
    assert path == tmp_path / "acme_widgets" / "PR_7_20261202T045012Z.json"

    doc = ReviewDocument(
        id="r_1",
        pr=PRInfo(
            owner="acme",
            repo="widgets",
            number=7,
            url="https://github.com/acme/widgets/pull/7",
            base_ref="main",
            head_ref="feature",
            head_sha="h" * 40,
        ),
        general=GeneralReview(summary="## Summary\nok", suggested_event="REQUEST_CHANGES"),
        files=[
            FileReview(
                path="src/app.py",
                comments=[InlineComment(id="c1", line=2, severity="bug", body="x")],
            )
        ],
        created_at=TS,
    )
    save_review(path, doc)
    assert load_review(path) == doc


def test_issue_comment_roundtrip(tmp_path: Path) -> None:
    path = issue_file_path(tmp_path, "acme_widgets", 3, TS)
    assert path.name == "ISSUE_3_20261202T045012Z.md"

    doc = IssueCommentDocument(
        id="i_1",
        issue_url="https://github.com/acme/widgets/issues/3",
        issue_number=3,
        issue_title='Crash on "save": fix',
        account="alice",
        created_at=TS,
        prechecks=IssuePrechecks(warnings=["Already assigned to @dave"], assignees=["dave"]),
        body="Hi!\n\n**Proposed approach**\n- fix `save()`\n\n---\nCould I be assigned?",
    )
    save_issue_comment(path, doc)

    text = path.read_text()
    assert text.startswith("---\nid: i_1\n")
    assert "Could I be assigned?" in text.split("---", 2)[2]
    assert load_issue_comment(path) == doc
