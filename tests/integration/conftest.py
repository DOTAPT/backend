import json

import pytest
from sqlalchemy import text


@pytest.fixture
def stored_user(db_scalar):
    def read(owner):
        return db_scalar(
            text("SELECT to_jsonb(u) FROM users u WHERE id=:owner").bindparams(
                owner=owner
            )
        )

    return read


@pytest.fixture
def cache(client):
    space = client.app.state.game.source.cache

    class CacheProbe:
        def key(self, resource):
            revision = (
                "v2"
                if resource.startswith("matches/") or resource.endswith("/matches")
                else "v1"
            )
            return f"{space.prefix}dotapt:opendota:{revision}:{resource}"

        def snapshot(self, resource):
            raw = client.portal.call(space.redis.get, self.key(resource))
            return json.loads(raw) if raw is not None else None

        def ttl(self, resource):
            return client.portal.call(space.redis.ttl, self.key(resource))

        def expire(self, resource):
            # Use server-side expiry in the past, without waiting for production TTLs.
            assert client.portal.call(space.redis.pexpireat, self.key(resource), 1)
            assert self.ttl(resource) == -2

        def clear(self):
            client.portal.call(space.clear)

    return CacheProbe()
