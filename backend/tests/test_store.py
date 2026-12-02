import multiprocessing
from pathlib import Path

import pytest

from app.core.models import Project, ReviewEntry
from app.core.store import NotFoundError, Store


def _review(i: int, run_id: str | None = None) -> ReviewEntry:
    return ReviewEntry(
        id=f"r_{i}",
        run_id=run_id,
        project="acme_widgets",
        file=f"reviews/acme_widgets/PR_{i}.json",
        pr_number=i,
        pr_url=f"https://github.com/acme/widgets/pull/{i}",
    )


def test_defaults_when_missing(store: Store) -> None:
    data = store.read()
    assert data.version == 1
    assert data.accounts == []
    assert data.settings.agent_mode == "acp"
    assert not store.path.exists()


def test_transaction_persists(store: Store) -> None:
    with store.transaction() as data:
        data.active_account = "alice"
    assert store.read().active_account == "alice"
    assert store.path.read_text().endswith("\n")


def test_transaction_rolls_back_on_error(store: Store) -> None:
    store.add_review(_review(1))
    with pytest.raises(RuntimeError), store.transaction() as data:
        data.reviews.clear()
        raise RuntimeError("boom")
    assert len(store.read().reviews) == 1


def test_review_crud(store: Store) -> None:
    store.add_review(_review(1, run_id="run_a"))
    store.add_review(_review(2))
    assert store.get_review("r_2").pr_number == 2
    assert store.find_review_by_run("run_a").id == "r_1"
    assert store.find_review_by_run("nope") is None

    updated = store.update_review("r_1", status="published", github_url="https://x")
    assert updated.status == "published"
    assert store.get_review("r_1").github_url == "https://x"

    with pytest.raises(NotFoundError):
        store.get_review("missing")
    with pytest.raises(NotFoundError):
        store.update_review("missing", status="failed")


def test_update_rejects_invalid_values(store: Store) -> None:
    store.add_review(_review(1))
    with pytest.raises(ValueError):
        store.update_review("r_1", status="bogus")
    assert store.get_review("r_1").status == "draft"


def test_settings_and_projects(store: Store) -> None:
    s = store.update_settings(agent_mode="api", api_model="gpt-x")
    assert (s.agent_mode, s.api_model) == ("api", "gpt-x")
    assert store.get_settings().acp_agent == "claude-code"
    with pytest.raises(ValueError):
        store.update_settings(agent_mode="nope")

    store.upsert_project("acme_widgets", Project(owner="acme", repo="widgets", path="p"))
    assert store.read().projects["acme_widgets"].repo == "widgets"


def _writer(path: str, start: int, count: int) -> None:
    s = Store(Path(path))
    for i in range(start, start + count):
        s.add_review(_review(i))


def test_concurrent_processes_do_not_lose_writes(store: Store) -> None:
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_writer, args=(str(store.path), n * 100, 20)) for n in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=60)
        assert p.exitcode == 0
    assert len(store.read().reviews) == 80
