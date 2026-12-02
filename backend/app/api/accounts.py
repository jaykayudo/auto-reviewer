"""GitHub accounts: list (with token status), add, remove, switch active."""

import asyncio

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_workspace
from app.core.accounts import (
    AccountStatus,
    account_status,
    add_account,
    remove_account,
    set_active_account,
)
from app.core.workspace import Workspace

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


class AccountIn(BaseModel):
    username: str


class ActiveIn(BaseModel):
    username: str


@router.get("")
async def list_accounts(
    verify: bool = False, ws: Workspace = Depends(get_workspace)
) -> list[AccountStatus]:
    """Accounts with whether a token was found (never the token). ``verify`` also asks
    GitHub which login each token belongs to."""
    data = ws.store.read()
    return list(
        await asyncio.gather(
            *(
                account_status(a.username, a.username == data.active_account, verify=verify)
                for a in data.accounts
            )
        )
    )


@router.post("", status_code=201)
async def create_account(body: AccountIn, ws: Workspace = Depends(get_workspace)) -> AccountStatus:
    account = add_account(ws.store, body.username)
    active = ws.store.read().active_account == account.username
    return await account_status(account.username, active, verify=True)


@router.delete("/{username}", status_code=204)
async def delete_account(username: str, ws: Workspace = Depends(get_workspace)) -> None:
    remove_account(ws.store, username)


@router.put("/active")
async def set_active(body: ActiveIn, ws: Workspace = Depends(get_workspace)) -> AccountStatus:
    set_active_account(ws.store, body.username)
    return await account_status(body.username, True)
