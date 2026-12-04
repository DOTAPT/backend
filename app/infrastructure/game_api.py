import asyncio
import logging
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, JsonValue, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.domain.errors import DomainError
from app.infrastructure.upstream import normalize

logger = logging.getLogger(__name__)


class Snapshot(BaseModel):
    data: list[JsonValue] | dict[str, JsonValue]
    fetched_at: datetime


class GameDataService:
    def __init__(self, http: httpx.AsyncClient, cache: Redis):
        self.http = http
        self.cache = cache
        self.limit = asyncio.Semaphore(5)

    async def get(self, resource: str, ttl: int, *, mapping: bool = False) -> Snapshot:
        is_match_resource = resource.startswith("matches/") or resource.endswith(
            "/matches"
        )
        revision = "v2" if is_match_resource else "v1"
        key = f"dotapt:opendota:{revision}:{resource}"
        try:
            cached = await self.cache.get(key)
            if cached:
                return Snapshot.model_validate_json(cached)
        except RedisError:
            logger.warning("Redis read failed for %s", resource)
        except ValidationError:
            pass
        try:
            async with self.limit:
                response = await self.http.get(resource)
            if response.status_code == 404:
                raise DomainError(404, "Resource not found")
            response.raise_for_status()
            data = normalize(resource, response.json())
            if not isinstance(data, dict if mapping else list):
                raise TypeError("Unexpected response")
            snapshot = Snapshot(data=data, fetched_at=datetime.now(UTC))
        except (ValueError, TypeError, httpx.HTTPError) as exc:
            raise DomainError(503, "Game data unavailable") from exc
        try:
            await self.cache.set(key, snapshot.model_dump_json(), ex=ttl)
        except RedisError:
            logger.warning("Redis write failed for %s", resource)
        return snapshot
