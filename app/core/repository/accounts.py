from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import Favorite, User


class AccountRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def find(self, identifier: str, by_email: bool) -> User | None:
        field = User.email if by_email else User.username
        return await self.db.scalar(
            select(User).where(func.lower(field) == func.lower(identifier))
        )

    async def favorites(self, owner: int) -> list[int]:
        query = (
            select(Favorite.hero_id)
            .where(Favorite.user_id == owner)
            .order_by(Favorite.hero_id)
        )
        return list(await self.db.scalars(query))

    async def save_favorite(self, owner: int, hero: int) -> None:
        await self.db.execute(
            insert(Favorite)
            .values(user_id=owner, hero_id=hero)
            .on_conflict_do_nothing()
        )

    async def remove_favorite(self, owner: int, hero: int) -> None:
        await self.db.execute(
            delete(Favorite).where(Favorite.user_id == owner, Favorite.hero_id == hero)
        )
