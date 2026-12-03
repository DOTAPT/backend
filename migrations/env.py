import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from app.core.database import engine
from app.domain.models import Base


def migrate(conn: Connection) -> None:
    context.configure(connection=conn, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run() -> None:
    async with engine.connect() as conn:
        await conn.run_sync(migrate)
    await engine.dispose()


asyncio.run(run())
