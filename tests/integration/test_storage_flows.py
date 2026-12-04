import logging
from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select, text

from app.domain.models import Favorite


def favorite_count(db_scalar, owner, hero):
    return db_scalar(
        select(func.count())
        .select_from(Favorite)
        .where(Favorite.user_id == owner, Favorite.hero_id == hero)
    )


def test_i5_1_1_favorite_lifecycle(client, account, db_scalar):
    url = "/api/favorites/14"
    assert client.put(url, headers=account.headers).status_code == 200
    assert favorite_count(db_scalar, account.id, 14) == 1
    r = client.get("/api/favorites", headers=account.headers)
    assert r.status_code == 200
    (hero,) = r.json()["heroes"]
    assert (hero["hero_id"], hero["details_available"], hero["name"]) == (
        14,
        True,
        "Pudge",
    )
    assert client.delete(url, headers=account.headers).status_code == 204
    assert favorite_count(db_scalar, account.id, 14) == 0


def test_i5_1_2_unique_and_private(client, account, other_account, db_scalar):
    for owner, hero in [(account, 14), (other_account, 2), (account, 14)]:
        assert (
            client.put(f"/api/favorites/{hero}", headers=owner.headers).status_code
            == 200
        )
    for owner, hero in [(account, 14), (other_account, 2)]:
        r = client.get("/api/favorites", headers=owner.headers)
        assert r.status_code == 200 and [h["hero_id"] for h in r.json()["heroes"]] == [
            hero
        ]
        assert favorite_count(db_scalar, owner.id, hero) == 1


def test_i5_1_3_preserve_favorite_without_details(
    client, account, db_scalar, cache, upstream
):
    url = "/api/favorites/14"
    assert client.put(url, headers=account.headers).status_code == 200
    cache.clear()
    upstream.offline = True
    r = client.get("/api/favorites", headers=account.headers)
    assert r.status_code == 200
    (hero,) = r.json()["heroes"]
    assert (hero["hero_id"], hero["details_available"]) == (14, False)
    assert favorite_count(db_scalar, account.id, 14) == 1
    calls = upstream.paths.copy()
    assert client.delete(url, headers=account.headers).status_code == 204
    assert favorite_count(db_scalar, account.id, 14) == 0 and upstream.paths == calls


def test_i8_1_miss_populates_redis_without_sql_changes(
    client, cache, db_scalar, upstream
):
    # Compare complete application tables in the dedicated, isolated test database.
    query = text("""SELECT jsonb_build_array(
       (SELECT jsonb_agg(u ORDER BY id) FROM users u),
       (SELECT jsonb_agg(s ORDER BY id) FROM sessions s),
       (SELECT jsonb_agg(f ORDER BY user_id, hero_id) FROM favorite_heroes f))""")
    before = db_scalar(query)
    start = datetime.now(UTC)
    assert cache.snapshot("heroStats") is None
    r = client.get("/api/heroes")
    assert r.status_code == 200 and upstream.paths == ["heroStats"]
    snapshot = cache.snapshot("heroStats")
    assert [(h["id"], h["name"]) for h in r.json()["heroes"]] == [
        (row["id"], row["localized_name"]) for row in snapshot["data"]
    ]
    assert start <= datetime.fromisoformat(snapshot["fetched_at"]) <= datetime.now(UTC)
    assert 21590 <= cache.ttl("heroStats") <= 21600
    assert db_scalar(query) == before


def test_i8_2_offline_source_with_and_without_cache(client, cache, upstream):
    first = client.get("/api/heroes")
    assert first.status_code == 200
    upstream.offline = True
    hit = client.get("/api/heroes")
    assert hit.status_code == 200 and hit.json() == first.json()
    assert upstream.paths == ["heroStats"]
    cache.clear()
    assert client.get("/api/heroes").status_code == 503
    assert cache.snapshot("heroStats") is None


@pytest.mark.parametrize(
    "path,resource,ttl",
    [
        ("/api/heroes", "heroStats", 21600),
        ("/api/counterpicks/recommendations", "heroes/2/matchups", 900),
        ("/api/heroes/2/builds", "heroes/2/matches", 3600),
        ("/api/patches", "constants/patch", 3600),
    ],
)
def test_i8_3_resource_expiry_and_revalidation(
    client, account, cache, upstream, path, resource, ttl
):
    def fetch():
        if path.endswith("/recommendations"):
            return client.post(
                path, headers=account.headers, json={"enemy_hero_ids": [2]}
            )
        return client.get(path, headers=account.headers)

    assert fetch().status_code == 200
    initial = cache.snapshot(resource)
    assert ttl - 10 <= cache.ttl(resource) <= ttl
    assert fetch().status_code == 200 and upstream.paths.count(resource) == 1
    cache.expire(resource)
    assert fetch().status_code == 200 and upstream.paths.count(resource) == 2
    refreshed = cache.snapshot(resource)
    assert datetime.fromisoformat(refreshed["fetched_at"]) > datetime.fromisoformat(
        initial["fetched_at"]
    )
    assert ttl - 10 <= cache.ttl(resource) <= ttl
    cache.expire(resource)
    upstream.responses[resource] = [{}]
    assert fetch().status_code == 503 and upstream.paths.count(resource) == 3
    assert cache.snapshot(resource) is None


def test_i8_4_redis_connection_failure(client, upstream, tmp_path, monkeypatch, caplog):
    # A nonexistent local socket produces a real Redis transport error.
    failed = Redis(unix_socket_path=str(tmp_path / "offline.sock"))
    space = client.app.state.game.source.cache
    with monkeypatch.context() as changes, caplog.at_level(logging.DEBUG):
        changes.setattr(space, "redis", failed)
        try:
            r = client.get("/api/heroes")
            assert r.status_code == 200 and r.json()["heroes"][0]["id"] == 2
            upstream.offline = True
            assert client.get("/api/heroes").status_code == 503
        finally:
            client.portal.call(failed.aclose)
    assert any(
        "redis" in r.getMessage().casefold()
        or "cache" in r.getMessage().casefold()
        or (r.exc_info and isinstance(r.exc_info[1], RedisError))
        for r in caplog.records
    ), "Expected Redis outage log"


def test_i8_5_clear_cache_keeps_personal_data(
    client, account, cache, db_scalar, upstream
):
    assert client.put("/api/favorites/14", headers=account.headers).status_code == 200
    assert cache.snapshot("heroStats") is not None
    query = text("""SELECT jsonb_build_array(to_jsonb(u),
        (SELECT jsonb_agg(s ORDER BY id) FROM sessions s WHERE s.user_id=u.id),
        (SELECT jsonb_agg(f ORDER BY hero_id) FROM favorite_heroes f WHERE f.user_id=u.id))
        FROM users u WHERE u.id=:owner""").bindparams(owner=account.id)
    before = db_scalar(query)
    cache.clear()
    assert cache.snapshot("heroStats") is None
    r = client.get("/api/favorites", headers=account.headers)
    assert r.status_code == 200 and [h["hero_id"] for h in r.json()["heroes"]] == [14]
    assert client.get("/api/heroes").status_code == 200
    assert upstream.paths.count("heroStats") == 2
    assert db_scalar(query) == before
    login = client.post(
        "/api/auth/login",
        json={"email": account.data["email"], "password": account.data["password"]},
    )
    assert login.status_code == 200 and login.json()["access_token"]
