from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from authx import AuthX, AuthXConfig
from authx.exceptions import AuthXException
from authx.schema import RequestToken
from jwt import InvalidTokenError
from pwdlib import PasswordHash
from pwdlib.hashers.bcrypt import BcryptHasher

from app.domain.errors import DomainError
from app.domain.models import Session
from app.domain.schemas import Access, Tokens
from app.settings import settings

passwords = PasswordHash((BcryptHasher(),))
jwt = AuthX(config=AuthXConfig(JWT_SECRET_KEY=settings.jwt_secret.get_secret_value()))


def issue_access(session: Session) -> Access:
    expiry = min(
        session.expires_at,
        datetime.now(UTC) + timedelta(minutes=settings.access_minutes),
    )
    token = jwt.create_access_token(
        str(session.user_id), expiry=expiry, data={"session_id": str(session.id)}
    )
    return Access(access_token=token, access_expires_at=expiry)


def issue_pair(session: Session) -> Tokens:
    refresh = jwt.create_refresh_token(
        str(session.user_id),
        expiry=session.expires_at,
        data={"session_id": str(session.id)},
    )
    return Tokens(
        **issue_access(session).model_dump(),
        refresh_token=refresh,
        session_expires_at=session.expires_at,
    )


def decode(raw: str, kind: Literal["access", "refresh"]) -> tuple[int, UUID]:
    try:
        payload = jwt.verify_token(
            RequestToken(token=raw, type=kind, location="headers"), verify_csrf=False
        )
        return int(payload.sub), UUID(payload.model_extra["session_id"])
    except (AuthXException, InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise DomainError(401, "Invalid session") from exc
