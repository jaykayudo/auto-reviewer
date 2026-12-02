import pytest

from app.core.diff_parser import parse_diff
from app.core.models import (
    FileReview,
    GeneralReview,
    InlineComment,
    PRInfo,
    ReviewDocument,
    UnanchoredComment,
)
from app.core.publishing import PublishError, build_review_payload, check_event_allowed

DIFF = """\
diff --git a/a.py b/a.py
index 1..2 100644
--- a/a.py
+++ b/a.py
@@ -1,3 +1,4 @@
 one
-two
+TWO
+three
 four
"""


def _doc(summary: str = "Overall fine.", **kw) -> ReviewDocument:
    return ReviewDocument(
        id="r_1",
        pr=PRInfo(
            owner="o", repo="r", number=1, url="u", base_ref="main", head_ref="f", head_sha="s"
        ),
        general=GeneralReview(summary=summary),
        **kw,
    )


def test_payload_filters_excluded_and_moves_invalid() -> None:
    doc = _doc(
        files=[
            FileReview(
                path="a.py",
                summary="Renames two.",
                comments=[
                    InlineComment(id="c1", line=2, severity="bug", body="wrong case"),
                    InlineComment(id="c2", line=3, severity="nit", body="skip me", included=False),
                    InlineComment(id="c3", line=99, severity="style", body="far away"),
                    InlineComment(id="c4", line=2, side="LEFT", severity="question", body="why?"),
                    InlineComment(
                        id="c5", line=3, start_line=2, severity="nit", body="range comment"
                    ),
                ],
            )
        ],
        unanchored=[UnanchoredComment(path="b.py", body="from submit", reason="not in diff")],
    )
    p = build_review_payload(doc, "REQUEST_CHANGES", parse_diff(DIFF))

    assert p.comments == [
        {"path": "a.py", "line": 2, "side": "RIGHT", "body": "**[bug]** wrong case"},
        {"path": "a.py", "line": 2, "side": "LEFT", "body": "**[question]** why?"},
        {
            "path": "a.py",
            "line": 3,
            "side": "RIGHT",
            "start_line": 2,
            "start_side": "RIGHT",
            "body": "**[nit]** range comment",
        },
    ]
    assert [m.line for m in p.moved] == [99]
    assert p.body == (
        "Overall fine.\n\n"
        "### File notes\n- **`a.py`**: Renames two.\n\n"
        "### Comments on lines outside the diff\n"
        "- `b.py`: from submit\n"
        "- `a.py:99`: **[style]** far away"
    )


def test_payload_trusts_anchors_without_diff() -> None:
    doc = _doc(
        files=[FileReview(path="a.py", comments=[InlineComment(id="c1", line=99, body="x")])]
    )
    p = build_review_payload(doc, "COMMENT")
    assert p.comments[0]["line"] == 99 and p.moved == []


def test_payload_rules() -> None:
    with pytest.raises(PublishError, match="non-empty"):
        build_review_payload(_doc(summary=" "), "APPROVE")
    with pytest.raises(PublishError, match="empty"):
        build_review_payload(_doc(summary=""), "COMMENT")
    only_comments = _doc(
        summary="",
        files=[FileReview(path="a.py", comments=[InlineComment(id="c", line=2, body="x")])],
    )
    assert build_review_payload(only_comments, "COMMENT").body == ""


def test_event_allowed_on_own_pr() -> None:
    check_event_allowed("COMMENT", "Bob", "bob")
    check_event_allowed("APPROVE", "alice", "bob")
    with pytest.raises(PublishError, match="your own"):
        check_event_allowed("APPROVE", "Bob", "bob")
    with pytest.raises(PublishError):
        check_event_allowed("REQUEST_CHANGES", "bob", "bob")
