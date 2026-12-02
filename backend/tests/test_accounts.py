import httpx
import pytest
import respx

from app.core import accounts
from app.core.accounts import (
    AccountError,
    account_status,
    add_account,
    env_key_candidates,
    remove_account,
    resolve_token,
    set_active_account,
)
from app.core.store import NotFoundError, Store


def test_env_key_candidates() -> None:
    assert env_key_candidates("codebestia") == ["codebestia_API_KEY", "CODEBESTIA_API_KEY"]
    assert env_key_candidates("other-user") == ["other-user_API_KEY", "OTHER_USER_API_KEY"]
    assert env_key_candidates("ABC") == ["ABC_API_KEY"]


def test_resolve_token_exact_then_normalized() -> None:
    env = {"other-user_API_KEY": "exact", "OTHER_USER_API_KEY": "normalized"}
    lookup = resolve_token("other-user", env)
    assert (lookup.token, lookup.key_used) == ("exact", "other-user_API_KEY")

    lookup = resolve_token("other-user", {"OTHER_USER_API_KEY": " tok "})
    assert (lookup.token, lookup.key_used) == ("tok", "OTHER_USER_API_KEY")
    assert lookup.expected_key == "other-user_API_KEY"


def test_resolve_token_missing_or_blank() -> None:
    lookup = resolve_token("bob", {"bob_API_KEY": "   "})
    assert not lookup.found
    assert lookup.key_used is None


def test_add_remove_and_activate(store: Store) -> None:
    add_account(store, "@alice")
    add_account(store, "bob")
    data = store.read()
    assert [a.username for a in data.accounts] == ["alice", "bob"]
    assert data.active_account == "alice"  # first account becomes active

    set_active_account(store, "bob")
    assert store.read().active_account == "bob"

    remove_account(store, "bob")
    assert store.read().active_account == "alice"

    with pytest.raises(NotFoundError):
        set_active_account(store, "ghost")
    with pytest.raises(NotFoundError):
        remove_account(store, "ghost")


@pytest.mark.parametrize("name", ["", "bad_name", "-lead", "a" * 40, "sp ace"])
def test_add_account_rejects_invalid(store: Store, name: str) -> None:
    with pytest.raises(AccountError):
        add_account(store, name)


def test_add_account_rejects_duplicate(store: Store) -> None:
    add_account(store, "alice")
    with pytest.raises(AccountError):
        add_account(store, "Alice")
    assert len(store.read().accounts) == 1


@respx.mock
async def test_account_status_verifies_login(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(accounts, "_env", lambda: {"alice_API_KEY": "ghp_SECRET123"})
    route = respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(200, json={"login": "alice"})
    )
    status = await account_status("alice", active=True, verify=True)
    assert status.token_found and status.verified_login == "alice"
    assert status.verify_error is None
    assert route.calls.last.request.headers["Authorization"] == "Bearer ghp_SECRET123"
    assert "ghp_SECRET123" not in status.model_dump_json()


@respx.mock
async def test_account_status_flags_mismatch_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(accounts, "_env", lambda: {"alice_API_KEY": "tok"})
    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(200, json={"login": "mallory"})
    )
    status = await account_status("alice", active=False, verify=True)
    assert "mallory" in status.verify_error

    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(401, json={"message": "Bad credentials"})
    )
    status = await account_status("alice", active=False, verify=True)
    assert status.verify_error == "Bad credentials"


async def test_account_status_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(accounts, "_env", lambda: {})
    status = await account_status("alice", active=False, verify=True)
    assert not status.token_found
    assert status.expected_env_key == "alice_API_KEY"
    assert status.verified_login is None
