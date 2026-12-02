"""The set of paths and services an operation works against.

Production code uses :meth:`Workspace.default`; tests build one rooted in a temp
directory (with a fake git remote), so nothing touches the real folders.
"""

import os
from collections.abc import Mapping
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

    # Env round-trip, so a subprocess (the MCP server an ACP agent launches) works
    # against the same folders as the run that started it.
    ENV_ROOT = "AUTO_REVIEWER_ROOT"

    def to_env(self) -> dict[str, str]:
        return {
            self.ENV_ROOT: str(self.root),
            "AUTO_REVIEWER_PROJECTS_DIR": str(self.projects_dir),
            "AUTO_REVIEWER_REVIEWS_DIR": str(self.reviews_dir),
            "AUTO_REVIEWER_ISSUES_DIR": str(self.issues_dir),
            "AUTO_REVIEWER_DATA_FILE": str(self.store.path),
        }

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Workspace":
        """The workspace described by :meth:`to_env` vars, else the default one."""
        env = os.environ if env is None else env
        if cls.ENV_ROOT not in env:
            return cls.default()
        projects = Path(env["AUTO_REVIEWER_PROJECTS_DIR"])
        return cls(
            root=Path(env[cls.ENV_ROOT]),
            projects_dir=projects,
            reviews_dir=Path(env["AUTO_REVIEWER_REVIEWS_DIR"]),
            issues_dir=Path(env["AUTO_REVIEWER_ISSUES_DIR"]),
            store=Store(Path(env["AUTO_REVIEWER_DATA_FILE"])),
            git=GitService(projects),
        )

    def rel(self, path: Path) -> str:
        """Path as stored in data.json: relative to the workspace root, POSIX style."""
        return path.resolve().relative_to(self.root.resolve()).as_posix()

    def abs(self, rel: str) -> Path:
        return self.root / rel

    def project_path(self, slug: str) -> Path:
        return self.projects_dir / slug
