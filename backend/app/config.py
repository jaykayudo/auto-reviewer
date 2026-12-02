"""Application configuration: filesystem layout and environment loading.

All runtime folders live at the repository root (one level above ``backend/``),
except ``data.json`` which lives in ``backend/data/``. Secrets (GitHub tokens,
LLM provider keys) are read from the root ``.env`` file.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
ENV_FILE = ROOT_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    backend_port: int = 8000
    web_origin: str = "http://localhost:3000"

    projects_dir: Path = ROOT_DIR / "projects"
    reviews_dir: Path = ROOT_DIR / "reviews"
    issues_dir: Path = ROOT_DIR / "issues"
    data_dir: Path = BACKEND_DIR / "data"

    @property
    def data_file(self) -> Path:
        return self.data_dir / "data.json"

    def ensure_dirs(self) -> None:
        for d in (self.projects_dir, self.reviews_dir, self.issues_dir, self.data_dir):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def to_root_relative(path: Path) -> str:
    """Path as stored in data.json: relative to the repository root, POSIX style."""
    return path.resolve().relative_to(ROOT_DIR).as_posix()


def from_root_relative(rel: str) -> Path:
    return ROOT_DIR / rel
