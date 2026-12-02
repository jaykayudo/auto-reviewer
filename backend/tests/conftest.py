from pathlib import Path

import pytest

from app.core.store import Store


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "data" / "data.json")
