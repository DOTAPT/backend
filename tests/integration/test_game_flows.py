from datetime import datetime

import pytest
from sqlalchemy import text


def test_i4_1_1_catalog_search_reuses_cache(client, upstream, cache, db_scalar):
    assert cache.snapshot("heroStats") is None
    catalog = client.get("/api/heroes")
    assert catalog.status_code == 200 and len(catalog.json()["heroes"]) == 3
    assert cache.snapshot("heroStats")["data"][0]["localized_name"] == "Axe"
    result = client.get("/api/heroes/search", params={"name": "pUdGe"})
    assert result.status_code == 200 and [
        h["name"] for h in result.json()["heroes"]
    ] == ["Pudge"]
    assert client.get("/api/heroes").json() == catalog.json()
    assert upstream.paths == ["heroStats"]
    assert db_scalar(text("SELECT to_regclass('public.heroes') IS NULL"))


def test_i4_1_2_search_without_matches(client, cache):
    r = client.get("/api/heroes/search", params={"name": "unknown_hero_zzz"})
    assert r.status_code == 200 and r.json()["heroes"] == []
    assert cache.snapshot("heroStats")["data"]


RECOMMEND = "/api/counterpicks/recommendations"


def test_i4_2_ranking_uses_both_enemy_samples(client, account, upstream, cache):
    upstream.responses["heroStats"].append({"id": 4, "localized_name": "Bloodseeker"})
    upstream.responses["heroes/4/matchups"] = [
        {"hero_id": 14, "wins": 5, "games_played": 10},
        {"hero_id": 1, "wins": 2, "games_played": 20},
    ]
    r = client.post(RECOMMEND, headers=account.headers, json={"enemy_hero_ids": [2, 4]})
    assert r.status_code == 200
    body = r.json()
    # Pudge: (60 + 0)/2; Anti-Mage: (-20 + 80)/2. Equal scores sort by hero ID.
    assert [(h["hero_id"], h["score"]) for h in body["recommendations"]] == [
        (1, 30),
        (14, 30),
    ]
    fetched = [
        datetime.fromisoformat(cache.snapshot(f"heroes/{i}/matchups")["fetched_at"])
        for i in [2, 4]
    ]
    assert min(fetched) <= datetime.fromisoformat(body["fetched_at"]) <= max(fetched)
    assert (
        "dataset_id" not in body
        and body.get("patch") is None
        and body.get("source_updated_at") is None
    )


@pytest.mark.parametrize("ids", [[2, 2], [999], [1, 2, 3, 4, 5, 6]])
def test_i4_3_invalid_enemy_ids(client, account, upstream, ids):
    r = client.post(RECOMMEND, headers=account.headers, json={"enemy_hero_ids": ids})
    assert r.status_code == 422 and not any(
        p.endswith("/matchups") for p in upstream.paths
    )


def test_i4_3_missing_source(client, account, upstream):
    upstream.offline = True
    assert (
        client.post(
            RECOMMEND, headers=account.headers, json={"enemy_hero_ids": [2]}
        ).status_code
        == 503
    )


def test_i6_1_1_build_list_then_details_from_cache(
    client, account, upstream, cache, db_scalar
):
    listing = "/api/heroes/2/builds"
    r = client.get(listing, headers=account.headers)
    assert r.status_code == 200 and r.json()["hero_id"] == 2
    detail = "/api/builds/" + r.json()["builds"][0]["id"]
    details = client.get(detail, headers=account.headers)
    assert details.status_code == 200
    assert [i["id"] for i in details.json()["items"]] == ["boots", "blink"]
    calls = upstream.paths.copy()
    upstream.offline = True
    for path, first in [(listing, r), (detail, details)]:
        repeat = client.get(path, headers=account.headers)
        assert repeat.status_code == 200 and repeat.json() == first.json()
    assert upstream.paths == calls
    assert 0 < cache.ttl("matches/101") <= 3600
    assert db_scalar(text("SELECT to_regclass('public.builds') IS NULL"))


def test_i6_1_2_missing_build_vs_source_failure(client, account, upstream, cache):
    url = "/api/builds/14:101"
    assert client.get(url, headers=account.headers).status_code == 404
    cache.clear()
    upstream.offline = True
    assert client.get(url, headers=account.headers).status_code == 503


def test_i7_1_1_detail_uses_cached_source_link(client, upstream):
    result = client.get("/api/patches")
    assert result.status_code == 200
    patch = next(p for p in result.json()["patches"] if p["id"] == 6)
    upstream.offline = True
    detail = client.get("/api/patches/6")
    assert detail.status_code == 200 and detail.json() == patch
    assert upstream.paths == ["constants/patch"]
    assert patch["release_date"] == "2025-05-22"
    assert (
        patch["details_url"] == upstream.responses["constants/patch"][1]["details_url"]
    )


def test_i7_1_2_missing_patch_link(client, cache):
    r = client.get("/api/patches/5")
    assert r.status_code == 200 and r.json()["version"] == "7.38"
    assert cache.snapshot("constants/patch") is not None
    assert r.json().get("details_url") is None
