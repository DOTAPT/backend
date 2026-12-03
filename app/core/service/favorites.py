from app.core.service.accounts import Accounts
from app.core.service.game import Game
from app.domain.errors import DomainError


async def list_favorites(accounts: Accounts, game: Game, owner: int) -> list[dict]:
    ids = await accounts.repo.favorites(owner)
    await accounts.db.commit()
    catalog = {}
    if ids:
        try:
            catalog = {h.id: h for h in await game.heroes()}
        except DomainError as exc:
            if exc.status != 503:
                raise
    return [
        {
            "hero_id": hero,
            "details_available": hero in catalog,
            "name": catalog[hero].name if hero in catalog else None,
            "image_url": catalog[hero].image_url if hero in catalog else None,
        }
        for hero in ids
    ]


async def add(accounts: Accounts, game: Game, owner: int, hero: int) -> None:
    await game.check_hero(hero)
    await accounts.repo.save_favorite(owner, hero)
    await accounts.db.commit()


async def remove(accounts: Accounts, owner: int, hero: int) -> None:
    await accounts.repo.remove_favorite(owner, hero)
    await accounts.db.commit()
