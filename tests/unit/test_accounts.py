from datetime import UTC, datetime, timedelta
from unittest.mock import create_autospec
from uuid import uuid4

import pytest
from app.api.v1 import accounts as routes
from app.core.di.annotated import active
from app.core.repository.accounts import AccountRepository
from app.core.service.accounts import Accounts
from app.domain.errors import DomainError
from app.domain.models import Session, User
from app.domain.schemas import Login, Refresh, Register, Rename
from app.infrastructure import auth
from authx import AuthX, AuthXConfig
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.anyio
PASSWORD = "example-test-password"


@pytest.fixture
def accounts():
    repo = create_autospec(AccountRepository, instance=True)
    repo.db = create_autospec(AsyncSession, instance=True)
    return Accounts(repo)


@pytest.fixture
def session(monkeypatch):
    issuer = AuthX(config=AuthXConfig(JWT_SECRET_KEY="local-unit-key-" * 4))
    monkeypatch.setattr(auth, "jwt", issuer)
    return Session(
        id=uuid4(), user_id=7, expires_at=datetime.now(UTC) + timedelta(days=1)
    )


@pytest.fixture(scope="module")
def password_hash():
    return auth.passwords.hash(PASSWORD)


@pytest.fixture
def user(password_hash):
    return User(
        id=7, username="Player", email="player@example.org", password_hash=password_hash
    )


async def test_b01_register(accounts):
    data = Register(username="  Player ", email="player@EXAMPLE.ORG", password=PASSWORD)
    result = await accounts.register(data)
    assert (result.username, result.email) == ("Player", "player@example.org")
    assert result.password_hash != PASSWORD
    assert auth.passwords.verify(PASSWORD, result.password_hash)
    accounts.db.add.assert_called_once_with(result)
    accounts.db.commit.assert_awaited_once()


@pytest.mark.parametrize(
    "name,email",
    [
        ("PLAYER", "second@example.org"),
        ("Other", "PLAYER@example.org"),
    ],
)
async def test_b02_conflict_rolls_back_registration(stored_accounts, name, email):
    await stored_accounts.register(
        Register(username="Player", email="player@example.org", password=PASSWORD)
    )
    with pytest.raises(DomainError) as error:
        await stored_accounts.register(
            Register(username=name, email=email, password=PASSWORD)
        )
    assert error.value.status == 409
    stored_accounts.db.rollback.assert_awaited_once()
    assert list(await stored_accounts.db.scalars(select(User.username))) == ["Player"]


async def test_b03_valid_password_creates_owner_session(accounts, user, session):
    accounts.repo.find.return_value = user
    # In PostgreSQL the session acquires its UUID on flush.
    accounts.db.add.side_effect = lambda record: setattr(record, "id", session.id)
    tokens = await accounts.login(Login(username=user.username, password=PASSWORD))
    stored = accounts.db.add.call_args.args[0]
    assert stored.user_id == user.id
    assert auth.decode(tokens.access_token, "access") == (user.id, stored.id)
    accounts.db.commit.assert_awaited_once()


async def test_b04_wrong_password_creates_no_session(accounts, user):
    accounts.repo.find.return_value = user
    with pytest.raises(DomainError) as error:
        await accounts.login(Login(username=user.username, password="wrong-password"))
    assert (error.value.status, str(error.value)) == (401, "Invalid credentials")
    accounts.db.add.assert_not_called()
    accounts.db.commit.assert_not_awaited()


async def test_b05_access_identifies_active_session(accounts, session):
    accounts.db.get.return_value = session
    token = auth.issue_access(session).access_token
    assert await accounts.session(token, "access") is session
    accounts.db.get.assert_awaited_once_with(Session, session.id)


@pytest.mark.parametrize("reason", ["refresh", "wrong-key", "expired"])
async def test_b06_reject_invalid_access(accounts, session, reason):
    if reason == "refresh":
        token = auth.issue_pair(session).refresh_token
    elif reason == "expired":
        session.expires_at = datetime.now(UTC) - timedelta(hours=1)
        token = auth.issue_access(session).access_token
    else:
        other = AuthX(config=AuthXConfig(JWT_SECRET_KEY="other-unit-key-" * 4))
        token = other.create_access_token(
            str(session.user_id), data={"session_id": str(session.id)}
        )
    with pytest.raises(DomainError) as error:
        await accounts.session(token, "access")
    assert error.value.status == 401
    accounts.db.get.assert_not_awaited()


async def test_b07_refresh_preserves_absolute_expiry(accounts, session):
    expiry = session.expires_at
    accounts.db.get.return_value = session
    data = Refresh(refresh_token=auth.issue_pair(session).refresh_token)
    result = await routes.refresh(data, accounts)
    assert auth.decode(result.access_token, "access") == (session.user_id, session.id)
    assert datetime.now(UTC) < result.access_expires_at <= expiry
    assert session.expires_at == expiry


async def test_b08_guest_has_no_profile_access(accounts):
    with pytest.raises(DomainError) as error:
        await active(accounts, None)
    assert error.value.status == 401
    accounts.db.get.assert_not_awaited()


async def test_b09_rename_only_owner(accounts, session, user):
    accounts.db.get.return_value = user
    original = (user.id, user.email, user.password_hash)
    response = await routes.rename(Rename(username="Renamed"), session, accounts)
    accounts.db.get.assert_awaited_once_with(User, session.user_id)
    accounts.db.commit.assert_awaited_once()
    assert user.username == response.username == "Renamed"
    assert (user.id, user.email, user.password_hash) == original


@pytest.mark.parametrize(
    "field,value", [("user_id", 9), ("password_hash", "forbidden")]
)
def test_b10_profile_schema_forbids_extra_fields(field, value):
    with pytest.raises(ValidationError) as error:
        Rename.model_validate({"username": "New", field: value})
    assert [(e["loc"], e["type"]) for e in error.value.errors()] == [
        ((field,), "extra_forbidden")
    ]


async def test_b27_logout_revokes_existing_token(accounts, session):
    token = auth.issue_access(session).access_token
    accounts.db.get.return_value = session
    await accounts.logout(session)
    assert session.revoked_at is not None
    accounts.db.commit.assert_awaited_once()
    with pytest.raises(DomainError) as error:
        await accounts.session(token, "access")
    assert error.value.status == 401


async def test_b29_profile_returns_only_public_owner_fields(accounts, session, user):
    accounts.db.get.return_value = user
    result = await routes.profile(session, accounts)
    accounts.db.get.assert_awaited_once_with(User, session.user_id)
    assert result.model_dump() == {
        "id": 7,
        "username": "Player",
        "email": "player@example.org",
    }


async def test_b05_session_must_belong_to_token_subject(accounts, session):
    token = auth.issue_access(session).access_token
    accounts.db.get.return_value = Session(
        id=session.id, user_id=session.user_id + 1, expires_at=session.expires_at
    )
    with pytest.raises(DomainError) as error:
        await accounts.session(token, "access")
    assert error.value.status == 401
