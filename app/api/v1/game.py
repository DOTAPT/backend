from fastapi import APIRouter, Response
from pydantic import PositiveInt

from app.core.di.annotated import AccountDep, Active, GameDep
from app.core.service import favorites
from app.domain.errors import DomainError
from app.domain.schemas import (
    Build,
    BuildList,
    Draft,
    FavoriteList,
    FavoriteState,
    Hero,
    HeroCatalog,
    Patch,
    Recommendations,
)

router = APIRouter(tags=["Game"])


@router.get("/heroes")
async def heroes(game: GameDep) -> HeroCatalog:
    return await game.hero_catalog()


@router.get("/heroes/search")
async def search(game: GameDep, name: str = "") -> dict[str, list[Hero]]:
    return {"heroes": await game.heroes(name)}


@router.get("/patches")
async def patches(game: GameDep) -> dict[str, list[Patch]]:
    return {"patches": await game.patches()}


@router.get("/patches/{patch_id}")
async def patch(patch_id: int, game: GameDep) -> Patch:
    for entry in await game.patches():
        if entry.id == patch_id:
            return entry
    raise DomainError(404, "Patch not found")


@router.post("/counterpicks/recommendations")
async def recommendations(
    data: Draft, active: Active, game: GameDep
) -> Recommendations:
    return await game.recommendations(data.enemy_hero_ids)


@router.get("/heroes/{hero_id}/builds", response_model=BuildList)
async def builds(hero_id: PositiveInt, active: Active, game: GameDep) -> dict:
    return await game.builds(hero_id)


@router.get("/builds/{build_id}", response_model=Build)
async def build(build_id: str, active: Active, game: GameDep) -> dict:
    import re

    match = re.fullmatch(r"([1-9][0-9]{0,8}):([1-9][0-9]{0,18})", build_id)
    if not match:
        raise DomainError(404, "Build not found")
    return await game.build(int(match[1]), int(match[2]))


@router.get("/favorites", response_model=FavoriteList)
async def saved(active: Active, service: AccountDep, game: GameDep) -> dict:
    return {"heroes": await favorites.list_favorites(service, game, active.user_id)}


@router.put("/favorites/{hero_id}", response_model=FavoriteState)
async def save(
    hero_id: PositiveInt, active: Active, service: AccountDep, game: GameDep
) -> dict:
    await favorites.add(service, game, active.user_id, hero_id)
    return {"hero_id": hero_id, "is_favorite": True}


@router.delete("/favorites/{hero_id}", status_code=204)
async def remove(hero_id: PositiveInt, active: Active, service: AccountDep) -> Response:
    await favorites.remove(service, active.user_id, hero_id)
    return Response(status_code=204)
