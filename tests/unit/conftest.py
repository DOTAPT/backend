from unittest.mock import create_autospec

import pytest
from app.core.repository.accounts import AccountRepository
from app.core.service.accounts import Accounts
from app.domain.models import Favorite, User
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def stored_accounts():
    # Execute the real repository statements against a fresh in-memory table.
    engine = create_engine("sqlite://")
    User.__table__.create(engine)
    Favorite.__table__.create(engine)
    try:
        with Session(engine) as storage:
            db = create_autospec(AsyncSession, instance=True)
            db.add.side_effect = storage.add
            db.rollback.side_effect = storage.rollback
            db.execute.side_effect = storage.execute
            db.scalars.side_effect = storage.scalars
            db.commit.side_effect = storage.commit
            yield Accounts(AccountRepository(db))
    finally:
        engine.dispose()
