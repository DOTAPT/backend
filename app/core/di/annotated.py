from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.database import sessions
from app.core.repository.accounts import AccountRepository
from app.core.service.accounts import Accounts
from app.core.service.game import Game
from app.domain.errors import DomainError
from app.domain.models import Session


async def accounts() -> AsyncIterator[Accounts]:
    async with sessions() as db:
        yield Accounts(AccountRepository(db))


AccountDep = Annotated[Accounts, Depends(accounts)]


async def active(
    service: AccountDep,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> Session:
    if credentials is None:
        raise DomainError(401, "Login required")
    return await service.session(credentials.credentials, "access")


def game(request: Request) -> Game:
    return request.app.state.game


Active = Annotated[Session, Depends(active)]
GameDep = Annotated[Game, Depends(game)]
