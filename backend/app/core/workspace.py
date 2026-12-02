"""The set of paths and services an operation works against.

Production code uses :meth:`Workspace.default`; tests build one rooted in a temp
directory (with a fake git remote), so nothing touches the real folders.
"""

from dataclasses import dataclass
from pathlib import Path

from app.config import ROOT_DIR, get_settings
from app.core.git_service import GitService
from app.core.store import Store, get_store


@dataclass
class Workspace:
    root: Path
    projects_dir: Path
    reviews_dir: Path
    issues_dir: Path
    store: Store
    git: GitService

    @classmethod
    def default(cls) -> "Workspace":
        s = get_settings()
        return cls(
            root=ROOT_DIR,
            projects_dir=s.projects_dir,
            reviews_dir=s.reviews_dir,
            issues_dir=s.issues_dir,
            store=get_store(),
            git=GitService(s.projects_dir),
        )

    def rel(self, path: Path) -> str:
        """Path as stored in data.json: relative to the workspace root, POSIX style."""
        return path.resolve().relative_to(self.root.resolve()).as_posix()

    def abs(self, rel: str) -> Path:
        return self.root / rel

    def project_path(self, slug: str) -> Path:
        return self.projects_dir / slug
