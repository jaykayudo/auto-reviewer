"""GitHub accounts: token lookup from env and account management in data.json.

A token for account ``username`` is read from ``{username}_API_KEY``. Because
shells can't export names with hyphens, ``{USERNAME}_API_KEY`` with ``-``
replaced by ``_`` is accepted as a fallback. Tokens are never stored or
returned by the API — only whether one was found.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from dotenv import dotenv_values
from pydantic import BaseModel

from app.config import ENV_FILE
from app.core.github_client import GitHubClient, GitHubError
from app.core.models import Account
from app.core.store import NotFoundError, Store


class AccountError(ValueError):
    pass


@dataclass(frozen=True)
class TokenLookup:
    username: str
    expected_key: str  # the primary name shown in the UI
    key_used: str | None  # which env var actually held the token
    token: str | None

    @property
    def found(self) -> bool:
        return self.token is not None


class AccountStatus(BaseModel):
    username: str
    active: bool
    token_found: bool
    expected_env_key: str
    env_key_used: str | None
    verified_login: str | None = None
    verify_error: str | None = None


def env_key_candidates(username: str) -> list[str]:
    exact = f"{username}_API_KEY"
    normalized = re.sub(r"[^A-Za-z0-9]", "_", username).upper() + "_API_KEY"
    return [exact] if normalized == exact else [exact, normalized]


def _env() -> dict[str, str]:
    """``.env`` values overlaid with the real environment (re-read on every call so
    tokens added to ``.env`` work without a restart)."""
    file_values = {k: v for k, v in dotenv_values(ENV_FILE).items() if v}
    return {**file_values, **os.environ}


def resolve_token(username: str, env: Mapping[str, str] | None = None) -> TokenLookup:
    env = _env() if env is None else env
    candidates = env_key_candidates(username)
    for key in candidates:
        if value := (env.get(key) or "").strip():
            return TokenLookup(username, candidates[0], key, value)
    return TokenLookup(username, candidates[0], None, None)


def require_token(username: str) -> str:
    lookup = resolve_token(username)
    if not lookup.token:
        raise AccountError(f"No GitHub token for {username!r}: set {lookup.expected_key} in .env")
    return lookup.token


async def verify_token(token: str) -> str:
    """Return the GitHub login the token belongs to."""
    async with GitHubClient(token) as gh:
        return await gh.get_authenticated_user()


async def account_status(username: str, active: bool, *, verify: bool = False) -> AccountStatus:
    lookup = resolve_token(username)
    status = AccountStatus(
        username=username,
        active=active,
        token_found=lookup.found,
        expected_env_key=lookup.expected_key,
        env_key_used=lookup.key_used,
    )
    if verify and lookup.token:
        try:
            status.verified_login = await verify_token(lookup.token)
            if status.verified_login.lower() != username.lower():
                status.verify_error = (
                    f"Token belongs to {status.verified_login!r}, not {username!r}"
                )
        except GitHubError as e:
            status.verify_error = e.message
    return status


# ── data.json management ──────────────────────────────────────────────────────

_USERNAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def add_account(store: Store, username: str) -> Account:
    username = username.strip().lstrip("@")
    if not _USERNAME_RE.match(username):
        raise AccountError(f"Invalid GitHub username: {username!r}")
    with store.transaction() as data:
        if any(a.username.lower() == username.lower() for a in data.accounts):
            raise AccountError(f"Account {username!r} already exists")
        account = Account(username=username)
        data.accounts.append(account)
        if data.active_account is None:
            data.active_account = username
    return account


def remove_account(store: Store, username: str) -> None:
    with store.transaction() as data:
        remaining = [a for a in data.accounts if a.username != username]
        if len(remaining) == len(data.accounts):
            raise NotFoundError(username)
        data.accounts = remaining
        if data.active_account == username:
            data.active_account = remaining[0].username if remaining else None


def set_active_account(store: Store, username: str) -> None:
    with store.transaction() as data:
        if not any(a.username == username for a in data.accounts):
            raise NotFoundError(username)
        data.active_account = username
