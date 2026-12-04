from sqlalchemy import func, select

from app.domain.models import Favorite


def add(client, account, hero):
    r = client.put(f"/api/favorites/{hero}", headers=account.headers)
    assert r.status_code == 200
    assert r.json() == {"hero_id": hero, "is_favorite": True}


def ids(client, account):
    r = client.get("/api/favorites", headers=account.headers)
    assert r.status_code == 200
    return sorted(h["hero_id"] for h in r.json()["heroes"])


def test_r22_list_only_owners_favorites(client, account, other_account):
    add(client, account, 2)
    add(client, other_account, 14)
    assert ids(client, account) == [2]
    assert ids(client, other_account) == [14]


def test_r23_idempotent_add(client, account, db_scalar):
    add(client, account, 14)
    add(client, account, 14)
    assert (
        db_scalar(
            select(func.count())
            .select_from(Favorite)
            .where(Favorite.user_id == account.id, Favorite.hero_id == 14)
        )
        == 1
    )
    assert ids(client, account) == [14]


def test_r24_remove_without_game_source(client, account, upstream):
    add(client, account, 14)
    client.portal.call(client.app.state.game.source.cache.clear)
    upstream.offline = True
    previous_requests = upstream.paths.copy()
    r = client.delete("/api/favorites/14", headers=account.headers)
    assert r.status_code == 204 and r.content == b""
    assert ids(client, account) == []
    assert upstream.paths == previous_requests


def test_r33_remove_only_selected_link(client, account, other_account):
    add(client, account, 14)
    add(client, account, 2)
    add(client, other_account, 14)
    r = client.delete("/api/favorites/14", headers=account.headers)
    assert r.status_code == 204 and r.content == b""
    assert ids(client, account) == [2]
    assert ids(client, other_account) == [14]
