import asyncio

import httpx
import pytest
from redis.exceptions import ConnectionError

from app.domain.errors import DomainError
from app.infrastructure.game_api import GameDataService


class OfflineCache:
    async def get(self, key):
        raise ConnectionError()

    async def set(self, key, data, ex):
        raise ConnectionError()


@pytest.mark.parametrize(
    "status,data,expected",
    [
        (200, [{"id": 1, "localized_name": "Anti-Mage"}], 200),
        (200, [{}], 503),
        (429, {}, 503),
    ],
)
def test_cache_outage_and_bad_upstream(status, data, expected):
    async def scenario():
        transport = httpx.MockTransport(
            lambda request: httpx.Response(status, json=data)
        )
        async with httpx.AsyncClient(
            transport=transport, base_url="https://example.org"
        ) as client:
            source = GameDataService(client, OfflineCache())
            if expected == 200:
                assert (await source.get("heroStats", 60)).data[0]["id"] == 1
            else:
                with pytest.raises(DomainError) as exc:
                    await source.get("heroStats", 60)
                assert exc.value.status == expected

    asyncio.run(scenario())
