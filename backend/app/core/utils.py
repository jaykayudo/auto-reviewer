"""Small shared helpers: time formatting, ids and atomic file writes."""

import os
import secrets
import tempfile
from datetime import UTC, datetime
from pathlib import Path


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def filename_timestamp(dt: datetime | None = None) -> str:
    """Filename-safe UTC timestamp, e.g. ``20261202T045012Z``."""
    return (dt or utc_now()).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def new_id(prefix: str) -> str:
    """Short random id such as ``r_7f3a2c1b``."""
    return f"{prefix}_{secrets.token_hex(4)}"


def atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically (temp file in same dir + fsync + replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
