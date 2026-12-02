"""Issue comment documents: ``issues/{project}/ISSUE_{number}_{timestamp}.md``.

Markdown with YAML frontmatter: metadata in the frontmatter, the comment itself
as the body, so the file stays readable and editable by hand.
"""

from datetime import datetime
from pathlib import Path

import frontmatter

from app.core.models import IssueCommentDocument
from app.core.utils import atomic_write_text, filename_timestamp


def issue_file_path(
    issues_dir: Path, project: str, issue_number: int, created_at: datetime | None = None
) -> Path:
    return issues_dir / project / f"ISSUE_{issue_number}_{filename_timestamp(created_at)}.md"


def dump_issue_comment(doc: IssueCommentDocument) -> str:
    meta = doc.model_dump(mode="json", exclude={"body"})
    return frontmatter.dumps(frontmatter.Post(doc.body, **meta), sort_keys=False) + "\n"


def save_issue_comment(path: Path, doc: IssueCommentDocument) -> None:
    atomic_write_text(path, dump_issue_comment(doc))


def load_issue_comment(path: Path) -> IssueCommentDocument:
    post = frontmatter.loads(path.read_text(encoding="utf-8"))
    return IssueCommentDocument.model_validate({**post.metadata, "body": post.content})
