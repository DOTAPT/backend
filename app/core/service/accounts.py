from asyncio import to_thread
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy.exc import IntegrityError

from app.core.repository.accounts import AccountRepository
from app.domain.errors import DomainError
from app.domain.models import Session, User
from app.domain.schemas import Login, Register, Tokens
from app.infrastructure.auth import decode, issue_pair, passwords
from app.settings import settings


class Accounts:
    def __init__(self, repository: AccountRepository):
        self.repo = repository
        self.db = repository.db

    async def commit_user(self) -> None:
        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise DomainError(409, "Username or email already in use") from exc

    async def register(self, data: Register) -> User:
        raw = data.password.get_secret_value()
        if len(raw.encode()) > 72:
            raise DomainError(422, "Password exceeds 72 bytes")
        user = User(
            username=data.username,
            email=data.email,
            password_hash=await to_thread(passwords.hash, raw),
        )
        self.db.add(user)
        await self.commit_user()
        return user

    async def login(self, data: Login) -> Tokens:
        user = await self.repo.find(data.email or data.username, data.email is not None)
        raw = data.password.get_secret_value()
        if (
            not user
            or len(raw.encode()) > 72
            or not await to_thread(passwords.verify, raw, user.password_hash)
        ):
            raise DomainError(401, "Invalid credentials")
        session = Session(
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=settings.session_days),
        )
        self.db.add(session)
        await self.db.commit()
        return issue_pair(session)

    async def session(self, token: str, kind: Literal["access", "refresh"]) -> Session:
        owner, sid = decode(token, kind)
        session = await self.db.get(Session, sid)
        if (
            not session
            or session.user_id != owner
            or session.revoked_at
            or session.expires_at <= datetime.now(UTC)
        ):
            raise DomainError(401, "Invalid session")
        await self.db.commit()
        return session

    async def logout(self, session: Session) -> None:
        session.revoked_at = datetime.now(UTC)
        await self.db.commit()

    async def profile(self, owner: int, username: str | None = None) -> User:
        user = await self.db.get(User, owner)
        if user is None:
            raise DomainError(401, "Unknown user")
        if username is not None:
            user.username = username
            await self.commit_user()
        return user
