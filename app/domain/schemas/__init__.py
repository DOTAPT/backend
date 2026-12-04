from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PositiveInt,
    SecretStr,
    StringConstraints,
    model_validator,
)

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Rename(Input):
    username: Name


class Register(Rename):
    email: EmailStr
    password: SecretStr = Field(min_length=8, max_length=72)


class Login(Input):
    email: EmailStr | None = None
    username: Name | None = None
    password: SecretStr = Field(max_length=72)

    @model_validator(mode="after")
    def one_identifier(self):
        if (self.email is None) == (self.username is None):
            raise ValueError("Supply exactly one identifier")
        return self


class Refresh(Input):
    refresh_token: SecretStr


class Profile(Rename):
    id: int
    email: EmailStr


class Registered(BaseModel):
    user_id: int
    message: str


class Access(BaseModel):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    access_expires_at: datetime


class Tokens(Access):
    refresh_token: str
    session_expires_at: datetime


class Draft(Input):
    enemy_hero_ids: list[Annotated[PositiveInt, Field(strict=True)]] = Field(
        min_length=1, max_length=5
    )

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.enemy_hero_ids)) != len(self.enemy_hero_ids):
            raise ValueError("Duplicate heroes")
        return self


class Hero(BaseModel):
    id: int
    name: str
    image_url: str | None = None
    roles: list[str] = []
    attribute: str | None = None
    attack_type: str | None = None


class HeroCatalog(BaseModel):
    heroes: list[Hero]
    fetched_at: datetime


class Recommendation(BaseModel):
    hero_id: int
    hero_name: str
    score: float
    win_rate: float | None = None
    pick_rate: float | None = None
    sample_size: int | None = None


class Recommendations(BaseModel):
    matchup_sample: str = "OpenDota hero matchups, rolling 365 days"
    rates_sample: str = "OpenDota heroStats pro aggregates"
    recommendations: list[Recommendation]
    patch: str | None = None
    fetched_at: datetime
    source_updated_at: datetime | None = None


class Patch(BaseModel):
    id: int
    version: str
    release_date: date
    details_url: str | None = None
    updated_at: datetime | None = None


class BuildSummary(BaseModel):
    id: str
    name: str
    patch: str | None = None
    won: bool | None = None


class BuildList(BaseModel):
    hero_id: int
    patch: str | None
    builds: list[BuildSummary]


class Purchase(BaseModel):
    id: str
    order: int
    time: int


class Upgrade(BaseModel):
    id: int
    name: str | None
    order: int


class Build(BuildSummary):
    hero_id: int
    items: list[Purchase]
    abilities: list[Upgrade]
    talents: list[Upgrade]


class FavoriteState(BaseModel):
    hero_id: int
    is_favorite: bool


class FavoriteHero(BaseModel):
    hero_id: int
    details_available: bool
    name: str | None
    image_url: str | None


class FavoriteList(BaseModel):
    heroes: list[FavoriteHero]
