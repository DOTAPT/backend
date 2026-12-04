from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, or_, select

from app.domain.models import Session, User
from app.infrastructure.auth import decode, jwt


def test_r01_register(client, signup_data):
    r = client.post("/api/auth/register", json=signup_data)
    assert r.status_code == 201
    assert isinstance(r.json()["user_id"], int) and r.json()["user_id"] > 0
    assert "password_hash" not in r.json()


@pytest.mark.parametrize("field", ["username", "email"])
def test_r02_duplicate(client, account, db_scalar, field):
    data = {
        **account.data,
        "username": "alt_" + account.data["username"],
        "email": "alt_" + account.data["email"],
    }
    data[field] = account.data[field].upper()
    r = client.post("/api/auth/register", json=data)
    assert r.status_code == 409
    matching = or_(
        func.lower(User.username) == data["username"].lower(),
        func.lower(User.email) == data["email"].lower(),
    )
    assert db_scalar(select(func.count()).select_from(User).where(matching)) == 1


@pytest.mark.parametrize("field", ["email", "username"])
def test_r03_invalid_registration(client, signup_data, field):
    data = signup_data.copy()
    if field == "email":
        data["email"] = "invalid"
    else:
        del data[field]
    r = client.post("/api/auth/register", json=data)
    assert r.status_code == 422
    assert any(e["loc"][-1] == field for e in r.json()["detail"])
    assert data["password"] not in r.text


def test_r04_login(account, db_scalar):
    tokens = account.tokens
    assert tokens["token_type"] == "Bearer"
    owner, sid = decode(tokens["access_token"], "access")
    assert owner == account.id
    assert decode(tokens["refresh_token"], "refresh") == (owner, sid)
    expiry = db_scalar(
        select(Session.expires_at).where(Session.id == sid, Session.user_id == owner)
    )
    assert (
        datetime.now(UTC)
        < datetime.fromisoformat(tokens["access_expires_at"])
        <= expiry
    )
    assert datetime.fromisoformat(tokens["session_expires_at"]) == expiry


def test_r05_wrong_password(client, account):
    r = client.post(
        "/api/auth/login",
        json={"username": account.data["username"], "password": "wrong"},
    )
    assert r.status_code == 401
    assert {"access_token", "refresh_token"}.isdisjoint(r.json())


def test_r06_active_session(client, account):
    r = client.get("/api/auth/session", headers=account.headers)
    assert r.status_code == 200
    assert r.json() == {"valid": True, "user_id": account.id}


def test_r07_refresh_after_access_expires(client, account, db_scalar):
    owner, sid = decode(account.tokens["refresh_token"], "refresh")
    expiry_query = select(Session.expires_at).where(Session.id == sid)
    original_expiry = db_scalar(expiry_query)
    expired = jwt.create_access_token(
        str(owner),
        expiry=datetime.now(UTC) - timedelta(minutes=5),
        data={"session_id": str(sid)},
    )
    assert (
        client.get(
            "/api/auth/session", headers={"Authorization": "Bearer " + expired}
        ).status_code
        == 401
    )
    r = client.post(
        "/api/auth/refresh", json={"refresh_token": account.tokens["refresh_token"]}
    )
    assert r.status_code == 200
    new = r.json()["access_token"]
    assert new != expired and decode(new, "access") == (owner, sid)
    assert db_scalar(expiry_query) == original_expiry


def test_r08_revoked_refresh(client, account):
    assert client.post("/api/auth/logout", headers=account.headers).status_code == 200
    r = client.post(
        "/api/auth/refresh", json={"refresh_token": account.tokens["refresh_token"]}
    )
    assert r.status_code == 401
    assert "access_token" not in r.json()


def test_r09_logout(client, account, db_scalar):
    _, sid = decode(account.tokens["access_token"], "access")
    r = client.post("/api/auth/logout", headers=account.headers)
    assert r.status_code == 200
    assert db_scalar(select(Session.revoked_at).where(Session.id == sid)) is not None
    assert client.get("/api/auth/session", headers=account.headers).status_code == 401


def test_r10_refresh_cannot_read_profile(client, account):
    r = client.get(
        "/api/profile",
        headers={"Authorization": "Bearer " + account.tokens["refresh_token"]},
    )
    assert r.status_code == 401
    assert {"email", "username"}.isdisjoint(r.json())


def test_r11_owner_profile(client, account):
    r = client.get("/api/profile", headers=account.headers)
    assert r.status_code == 200
    assert r.json() == {
        "id": account.id,
        "username": account.data["username"],
        "email": account.data["email"],
    }


def test_r12_rename(client, account, db_scalar):
    name = account.data["username"] + "_new"
    r = client.patch("/api/profile", headers=account.headers, json={"username": name})
    assert r.status_code == 200
    assert r.json() == {
        "id": account.id,
        "username": name,
        "email": account.data["email"],
    }
    assert db_scalar(select(User.username).where(User.id == account.id)) == name


@pytest.mark.parametrize("field", ["password_hash", "user_id"])
def test_r13_reject_forbidden_profile_change(
    client, account, other_account, db_scalar, field
):
    column = select(User.password_hash).where(User.id == account.id)
    original_hash = db_scalar(column)
    data = {
        "username": "forbidden",
        field: other_account.id if field == "user_id" else "new_hash",
    }
    r = client.patch("/api/profile", headers=account.headers, json=data)
    assert r.status_code in (422, 403)
    assert db_scalar(column) == original_hash
    for owner in [account, other_account]:
        assert (
            db_scalar(select(User.username).where(User.id == owner.id))
            == owner.data["username"]
        )


@pytest.mark.parametrize("path", ["/api/profile", "/api/favorites"])
def test_r27_guest_denied(client, account, path):
    r = client.get(path)
    assert r.status_code == 401
    assert {"heroes", "email", "username"}.isdisjoint(r.json())


def test_r32_account_delete_unavailable(client, account):
    r = client.delete("/api/profile", headers=account.headers)
    assert r.status_code in (404, 405)
    profile = client.get("/api/profile", headers=account.headers)
    assert profile.status_code == 200 and profile.json()["id"] == account.id
