"""Fixtures for REST and integration tests. Run against a dedicated, migrated PostgreSQL and test Redis."""

from dataclasses import dataclass
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient


class OpenDotaStub:
    def __init__(self):
        self.paths = []
        self.offline = False
        self.responses = {
            "heroStats": [
                {"id": 2, "localized_name": "Axe"},
                {"id": 14, "localized_name": "Pudge"},
                {"id": 1, "localized_name": "Anti-Mage"},
            ],
            "heroes/2/matchups": [
                {"hero_id": 14, "wins": 2, "games_played": 10},
                {"hero_id": 1, "wins": 6, "games_played": 10},
            ],
            "heroes/2/matches": [{"match_id": 101}],
            "matches/101": {
                "players": [
                    {
                        "hero_id": 2,
                        "purchase_log": [
                            {"key": "boots", "time": 0},
                            {"key": "blink", "time": 440},
                        ],
                        "ability_upgrades_arr": [7, 11],
                    },
                ]
            },
            "constants/ability_ids": {"7": "axe_call", "11": "special_bonus_hp"},
            "constants/patch": [
                {"id": 5, "name": "7.38", "date": "2025-02-19T00:00:00Z"},
                {
                    "id": 6,
                    "name": "7.39",
                    "date": "2025-05-22T00:00:00Z",
                    "details_url": "https://www.dota2.com/news/updates/739",
                },
            ],
        }

    def respond(self, request):
        path = request.url.path.strip("/")
        self.paths.append(path)
        if self.offline:
            raise httpx.ConnectError("Test source offline", request=request)
        return httpx.Response(200, json=self.responses[path])


class TestKeyspace:
    """Keep the application's cache operations inside this test's own Redis keys."""

    def __init__(self, redis):
        self.redis = redis
        self.prefix = f"rest-test:{uuid4().hex}:"
        self.keys = set()

    async def get(self, key):
        return await self.redis.get(self.prefix + key)

    async def set(self, key, value, ex):
        key = self.prefix + key
        self.keys.add(key)
        return await self.redis.set(key, value, ex=ex)

    async def clear(self):
        if self.keys:
            await self.redis.delete(*self.keys)
            self.keys.clear()


@pytest.fixture
def upstream():
    return OpenDotaStub()


@pytest.fixture
def client(upstream):
    from app.main import app

    with TestClient(app) as client:
        source = app.state.game.source
        http = httpx.AsyncClient(
            base_url="https://opendota.test/",
            transport=httpx.MockTransport(upstream.respond),
        )
        cache = TestKeyspace(source.cache)
        source.http = http
        source.cache = cache
        try:
            yield client
        finally:
            client.portal.call(cache.clear)
            client.portal.call(http.aclose)


@pytest.fixture
def db_scalar(client):
    from app.core.database import sessions

    async def query(statement):
        async with sessions() as db:
            return await db.scalar(statement)

    return lambda statement: client.portal.call(query, statement)


@pytest.fixture
def signup_data():
    name = "rest_" + uuid4().hex
    return {
        "username": name,
        "email": name + "@example.org",
        "password": "rest-test-password",
    }


@dataclass
class Account:
    id: int
    data: dict
    tokens: dict

    @property
    def headers(self):
        return {"Authorization": "Bearer " + self.tokens["access_token"]}


@pytest.fixture
def create_account(client):
    def create(data):
        registered = client.post("/api/auth/register", json=data)
        assert registered.status_code == 201
        login = client.post(
            "/api/auth/login",
            json={"email": data["email"], "password": data["password"]},
        )
        assert login.status_code == 200
        return Account(registered.json()["user_id"], data, login.json())

    return create


@pytest.fixture
def account(signup_data, create_account):
    return create_account(signup_data)


@pytest.fixture
def other_account(create_account):
    name = "second_" + uuid4().hex
    return create_account(
        {
            "username": name,
            "email": name + "@example.org",
            "password": "other-test-password",
        }
    )
