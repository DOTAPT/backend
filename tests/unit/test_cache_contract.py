import logging
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest
from app.domain.errors import DomainError
from app.infrastructure.game_api import GameDataService, Snapshot
from redis.exceptions import ConnectionError

pytestmark = pytest.mark.anyio
KEY = "dotapt:opendota:v1:heroStats"
DATA = [{"id": 14, "localized_name": "Pudge"}]


def upstream(data):
    return httpx.AsyncClient(
        base_url="https://source.example",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=data)),
    )


async def test_b19_cache_hit_does_not_fetch():
    cached = Snapshot(data=DATA, fetched_at=datetime(2026, 1, 1, tzinfo=UTC))
    cache = AsyncMock()
    cache.get.return_value = cached.model_dump_json()
    http = AsyncMock(spec=httpx.AsyncClient)
    result = await GameDataService(http, cache).get("heroStats", 60)
    assert result == cached
    cache.get.assert_awaited_once_with(KEY)
    http.get.assert_not_awaited()


async def test_b20_expired_key_refreshes_data_and_ttl(monkeypatch):
    now = datetime(2026, 1, 1, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return now.astimezone(tz)

    monkeypatch.setattr("app.infrastructure.game_api.datetime", Clock)
    # Expired keys are indistinguishable from missing keys to Redis GET.
    cache = AsyncMock()
    cache.get.return_value = None
    async with upstream(DATA) as http:
        result = await GameDataService(http, cache).get("heroStats", 60)
    assert [(h["id"], h["localized_name"]) for h in result.data] == [(14, "Pudge")]
    assert result.fetched_at == now
    cache.get.assert_awaited_once_with(KEY)
    args, kwargs = cache.set.await_args
    assert (args[0], kwargs) == (KEY, {"ex": 60})
    assert Snapshot.model_validate_json(args[1]) == result


@pytest.mark.parametrize(
    "bad", [[{"localized_name": "Pudge"}], [{"id": "bad", "localized_name": "Pudge"}]]
)
async def test_b21_invalid_upstream_never_cached(bad):
    cache = AsyncMock()
    cache.get.return_value = None
    async with upstream(bad) as http:
        with pytest.raises(DomainError) as error:
            await GameDataService(http, cache).get("heroStats", 60)
    assert error.value.status == 503
    cache.set.assert_not_awaited()


async def test_b22_redis_outage_returns_source_and_logs(caplog):
    cache = AsyncMock()
    cache.get.side_effect = cache.set.side_effect = ConnectionError("redis offline")
    with caplog.at_level(logging.DEBUG):
        async with upstream(DATA) as http:
            result = await GameDataService(http, cache).get("heroStats", 60)
    assert result.data[0]["id"] == 14
    assert any(
        any(
            word in record.getMessage().casefold()
            for word in ("redis", "cache", "кэш", "кеш")
        )
        or (record.exc_info and isinstance(record.exc_info[1], ConnectionError))
        for record in caplog.records
    ), "Redis outage must be recorded in the log"
