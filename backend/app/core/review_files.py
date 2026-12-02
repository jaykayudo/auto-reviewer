"""Review documents: ``reviews/{project}/PR_{number}_{timestamp}.json``."""

from datetime import datetime
from pathlib import Path

from app.core.models import ReviewDocument
from app.core.utils import atomic_write_text, filename_timestamp


def review_file_path(
    reviews_dir: Path, project: str, pr_number: int, created_at: datetime | None = None
) -> Path:
    return reviews_dir / project / f"PR_{pr_number}_{filename_timestamp(created_at)}.json"


def save_review(path: Path, doc: ReviewDocument) -> None:
    atomic_write_text(path, doc.model_dump_json(indent=2) + "\n")


def load_review(path: Path) -> ReviewDocument:
    return ReviewDocument.model_validate_json(path.read_text(encoding="utf-8"))
