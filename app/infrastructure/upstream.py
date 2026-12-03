"""Validate and retain only fields used by DOTAPT before writing to Redis."""

from datetime import datetime

from pydantic import BaseModel, Field, PositiveInt, TypeAdapter


class HeroRow(BaseModel):
    id: PositiveInt
    pro_pick: int | None = None
    pro_win: int | None = None
    localized_name: str
    img: str | None = None
    primary_attr: str | None = None
    attack_type: str | None = None
    roles: list[str] = []


class Matchup(BaseModel):
    hero_id: PositiveInt
    wins: int = Field(ge=0)
    games_played: int = Field(ge=0)


class PatchRow(BaseModel):
    id: int
    name: str
    date: datetime


class MatchRef(BaseModel):
    match_id: PositiveInt


class Purchase(BaseModel):
    key: str
    time: int


class Player(BaseModel):
    hero_id: int
    purchase_log: list[Purchase] | None = None
    ability_upgrades_arr: list[int] | None = None


class Match(BaseModel):
    players: list[Player]
    patch: int | None = None


schemas = {
    key: TypeAdapter(model)
    for key, model in {
        "heroStats": list[HeroRow],
        "patch": list[PatchRow],
        "matchups": list[Matchup],
        "matches": list[MatchRef],
        "match": Match,
        "ability_ids": dict[str, str],
    }.items()
}


def normalize(resource: str, data: object) -> list | dict:
    key = "match" if resource.startswith("matches/") else resource.split("/")[-1]
    adapter = schemas[key]
    return adapter.dump_python(adapter.validate_python(data), mode="json")
