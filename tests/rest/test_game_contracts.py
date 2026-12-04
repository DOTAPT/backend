from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from app.infrastructure import game_api


def test_r14_public_catalog(client):
    r = client.get("/api/heroes")
    assert r.status_code == 200
    assert sorted((h["id"], h["name"]) for h in r.json()["heroes"]) == [
        (1, "Anti-Mage"),
        (2, "Axe"),
        (14, "Pudge"),
    ]


def test_r15_search_by_name(client):
    r = client.get("/api/heroes/search", params={"name": "pUdGe"})
    assert r.status_code == 200
    assert [(h["id"], h["name"]) for h in r.json()["heroes"]] == [(14, "Pudge")]


def test_r16_empty_search(client):
    r = client.get("/api/heroes/search", params={"name": "hero_missing"})
    assert r.status_code == 200
    assert r.json()["heroes"] == []


URL = "/api/counterpicks/recommendations"


def test_r17_ranked_recommendations(client, account):
    before = datetime.now(UTC)
    r = client.post(URL, headers=account.headers, json={"enemy_hero_ids": [2]})
    assert r.status_code == 200
    body = r.json()
    assert [
        (x["hero_id"], x["score"], x["sample_size"]) for x in body["recommendations"]
    ] == [(14, 60, 10), (1, -20, 10)]
    assert before <= datetime.fromisoformat(body["fetched_at"]) <= datetime.now(UTC)
    assert body["patch"] is None and body["source_updated_at"] is None


@pytest.mark.parametrize("ids", [[1, 2, 3, 4, 5, 6], [2, 2], [999]])
def test_r18_invalid_draft(client, account, ids, upstream):
    with patch(
        "app.core.service.game.rank", side_effect=AssertionError("unexpected ranking")
    ) as rank:
        r = client.post(URL, headers=account.headers, json={"enemy_hero_ids": ids})
    assert r.status_code == 422
    rank.assert_not_called()
    assert not any(path.endswith("/matchups") for path in upstream.paths)


def test_r19_builds_for_hero(client, account):
    r = client.get("/api/heroes/2/builds", headers=account.headers)
    assert r.status_code == 200
    assert r.json()["hero_id"] == 2
    assert [b["id"] for b in r.json()["builds"]] == ["2:101"]


def test_r20_build_details(client, account):
    r = client.get("/api/builds/2:101", headers=account.headers)
    assert r.status_code == 200
    body = r.json()
    assert (body["id"], body["hero_id"]) == ("2:101", 2)
    assert body["items"] == [
        {"id": "boots", "order": 1, "time": 0},
        {"id": "blink", "order": 2, "time": 440},
    ]
    assert body["abilities"] == [{"id": 7, "name": "axe_call", "order": 1}]
    assert body["talents"] == [{"id": 11, "name": "special_bonus_hp", "order": 2}]


def test_r21_build_not_found_in_existing_match(client, account):
    r = client.get("/api/builds/14:101", headers=account.headers)
    assert r.status_code == 404
    assert "items" not in r.json()


def test_r25_public_patches(client):
    r = client.get("/api/patches")
    assert r.status_code == 200
    assert sorted((p["version"], p["release_date"]) for p in r.json()["patches"]) == [
        ("7.38", "2025-02-19"),
        ("7.39", "2025-05-22"),
    ]


def test_r26_patch_without_url(client):
    r = client.get("/api/patches/5")
    assert r.status_code == 200
    assert r.json()["version"] == "7.38"
    assert r.json().get("details_url") is None


def test_r28_unavailable_source_empty_cache(client, upstream):
    upstream.offline = True
    r = client.get("/api/heroes")
    assert r.status_code == 503
    assert "heroes" not in r.json()


@pytest.mark.parametrize(
    "value", ["not-an-id", {"id": 2}, "2"], ids=["text", "object", "numeric-string"]
)
def test_r29_ids_must_be_json_integers(client, account, value):
    r = client.post(URL, headers=account.headers, json={"enemy_hero_ids": [value]})
    assert r.status_code == 422
    assert any("enemy_hero_ids" in entry["loc"] for entry in r.json()["detail"])


def test_r30_catalog_reports_fetch_time_on_load_and_cache_hit(
    client, upstream, monkeypatch
):
    fetched = datetime(2026, 1, 1, tzinfo=UTC)
    now = fetched

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return now.astimezone(tz)

    monkeypatch.setattr(game_api, "datetime", Clock)
    first = client.get("/api/heroes")
    now += timedelta(minutes=5)
    cached = client.get("/api/heroes")
    assert upstream.paths == ["heroStats"]
    for response in (first, cached):
        assert response.status_code == 200
        body = response.json()
        assert "dataset_id" not in body
        assert "fetched_at" in body, "Catalog response is missing fetched_at"
        assert datetime.fromisoformat(body["fetched_at"]) == fetched


@pytest.mark.parametrize("path", ["/api/heroes", "/api/patches"])
@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
def test_r31_game_resources_read_only(client, account, method, path):
    original = client.get(path)
    assert original.status_code == 200
    r = client.request(
        method, path, headers=account.headers, json={"id": 2, "name": "Changed"}
    )
    assert r.status_code in (403, 404, 405)
    assert client.get(path).json() == original.json()


def test_r34_patch_preserves_source_link(client):
    r = client.get("/api/patches/6")
    assert r.status_code == 200
    body = r.json()
    assert (body["version"], body["release_date"]) == ("7.39", "2025-05-22")
    assert body["details_url"] == "https://www.dota2.com/news/updates/739"
