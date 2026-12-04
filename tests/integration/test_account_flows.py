from datetime import UTC, datetime, timedelta

import pytest
from authx import AuthX, AuthXConfig
from sqlalchemy import func, or_, select, text

from app.domain.models import Session, User
from app.infrastructure.auth import decode, jwt, passwords


def bearer(token):
    return {"Authorization": "Bearer " + token}


def login(client, account):
    data = {"username": account.data["username"], "password": account.data["password"]}
    response = client.post("/api/auth/login", json=data)
    assert response.status_code == 200
    return response.json()


def test_i1_1_registration_persisted(client, signup_data, stored_user, db_scalar):
    data = dict(
        signup_data,
        username="  " + signup_data["username"] + "  ",
        email=signup_data["email"].replace("example.org", "EXAMPLE.ORG"),
    )
    response = client.post("/api/auth/register", json=data)
    assert response.status_code == 201
    assert "password_hash" not in response.json()
    user = stored_user(response.json()["user_id"])
    assert (user["username"], user["email"]) == (
        signup_data["username"],
        signup_data["email"],
    )
    assert passwords.verify(data["password"], user["password_hash"])
    assert (
        db_scalar(
            select(func.count()).select_from(User).where(User.email == user["email"])
        )
        == 1
    )
    assert user.get("created_at") and user.get("updated_at"), (
        "users needs created_at and updated_at"
    )
    assert datetime.fromisoformat(user["created_at"]) <= datetime.fromisoformat(
        user["updated_at"]
    )


@pytest.mark.parametrize("field", ["username", "email"])
def test_i1_2_case_insensitive_conflict(client, account, db_scalar, field):
    data = dict(
        account.data,
        username="new_" + account.data["username"],
        email="new_" + account.data["email"],
    )
    data[field] = account.data[field].upper()
    assert client.post("/api/auth/register", json=data).status_code == 409
    matching = or_(
        func.lower(User.username) == data["username"].lower(),
        func.lower(User.email) == data["email"].lower(),
    )
    assert db_scalar(select(func.count()).select_from(User).where(matching)) == 1


def test_i2_1_login_stores_session(client, account, db_scalar):
    tokens = login(client, account)
    owner, sid = decode(tokens["access_token"], "access")
    assert owner == account.id and decode(tokens["refresh_token"], "refresh") == (
        owner,
        sid,
    )
    row = db_scalar(
        text("SELECT to_jsonb(s) FROM sessions s WHERE id=:sid").bindparams(sid=sid)
    )
    assert row["user_id"] == owner and row["revoked_at"] is None
    assert datetime.fromisoformat(row["expires_at"]) == datetime.fromisoformat(
        tokens["session_expires_at"]
    )
    assert (
        datetime.now(UTC)
        < datetime.fromisoformat(tokens["access_expires_at"])
        <= datetime.fromisoformat(row["expires_at"])
    )
    assert tokens["token_type"] == "Bearer"
    assert tokens["access_token"] not in str(row) and tokens[
        "refresh_token"
    ] not in str(row)


def test_i2_2_failed_login_leaves_sessions_unchanged(client, account, db_scalar):
    count = (
        select(func.count()).select_from(Session).where(Session.user_id == account.id)
    )
    before = db_scalar(count)
    response = client.post(
        "/api/auth/login",
        json={"email": account.data["email"], "password": "incorrect"},
    )
    assert response.status_code == 401
    assert {"access_token", "refresh_token"}.isdisjoint(response.json())
    assert db_scalar(count) == before


def test_i2_3_1_active_session_loads_owner(client, account, db_scalar):
    owner, sid = decode(account.tokens["access_token"], "access")
    assert (
        db_scalar(
            select(Session.user_id).where(
                Session.id == sid,
                Session.revoked_at.is_(None),
                Session.expires_at > datetime.now(UTC),
            )
        )
        == owner
    )
    r = client.get("/api/profile", headers=account.headers)
    assert r.status_code == 200 and r.json()["id"] == owner


def test_i2_3_2_revocation_blocks_both_tokens(client, account, db_scalar):
    _, sid = decode(account.tokens["access_token"], "access")
    assert client.post("/api/auth/logout", headers=account.headers).status_code == 200
    assert db_scalar(select(Session.revoked_at).where(Session.id == sid)) is not None
    assert client.get("/api/profile", headers=account.headers).status_code == 401
    assert (
        client.post(
            "/api/auth/refresh", json={"refresh_token": account.tokens["refresh_token"]}
        ).status_code
        == 401
    )


def test_i2_3_3_refresh_and_reuse(client, account, db_scalar):
    owner, sid = decode(account.tokens["refresh_token"], "refresh")
    expiry = select(Session.expires_at).where(Session.id == sid)
    before = db_scalar(expiry)
    expired = jwt.create_access_token(
        str(owner),
        expiry=datetime.now(UTC) - timedelta(days=1),
        data={"session_id": str(sid)},
    )
    assert client.get("/api/profile", headers=bearer(expired)).status_code == 401
    data = {"refresh_token": account.tokens["refresh_token"]}
    r = client.post("/api/auth/refresh", json=data)
    assert r.status_code == 200
    headers = bearer(r.json()["access_token"])
    profile = client.get("/api/profile", headers=headers)
    assert profile.status_code == 200 and profile.json()["id"] == owner
    assert db_scalar(expiry) == before
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.post("/api/auth/refresh", json=data).status_code == 401


def test_i2_3_4_wrong_token_contexts(client, account, other_account):
    owner, sid = decode(account.tokens["access_token"], "access")
    claims = {"session_id": str(sid)}
    other_issuer = AuthX(
        config=AuthXConfig(JWT_SECRET_KEY="integration-only-other-key-" * 2)
    )
    tokens = {
        "type": account.tokens["refresh_token"],
        "signature": other_issuer.create_access_token(str(owner), data=claims),
        "expired": jwt.create_access_token(
            str(owner), expiry=datetime.now(UTC) - timedelta(days=1), data=claims
        ),
        "owner": jwt.create_access_token(str(other_account.id), data=claims),
    }
    for reason, token in tokens.items():
        assert client.get("/api/profile", headers=bearer(token)).status_code == 401, (
            reason
        )
    assert (
        client.post(
            "/api/auth/refresh", json={"refresh_token": account.tokens["access_token"]}
        ).status_code
        == 401
    )


def test_i2_3_5_logout_preserves_second_session(client, account, db_scalar):
    tokens = login(client, account)
    _, second = decode(tokens["access_token"], "access")
    _, first = decode(account.tokens["access_token"], "access")
    assert first != second
    assert client.post("/api/auth/logout", headers=account.headers).status_code == 200
    assert db_scalar(select(Session.revoked_at).where(Session.id == first)) is not None
    r = client.get("/api/profile", headers=bearer(tokens["access_token"]))
    assert r.status_code == 200 and r.json()["id"] == account.id


def test_i3_1_1_profile_change_persists(client, account, other_account, stored_user):
    old = stored_user(account.id)
    other = stored_user(other_account.id)
    before = client.get("/api/profile", headers=account.headers)
    assert before.status_code == 200 and before.json()["username"] == old["username"]
    new = old["username"] + "_edited"
    patch = client.patch(
        "/api/profile", headers=account.headers, json={"username": new}
    )
    assert patch.status_code == 200
    read = client.get("/api/profile", headers=account.headers)
    assert read.status_code == 200 and read.json() == {
        "username": new,
        "email": old["email"],
        "id": account.id,
    }
    saved = stored_user(account.id)
    assert saved["username"] == new and saved["password_hash"] == old["password_hash"]
    assert stored_user(other_account.id) == other
    assert old.get("updated_at") and saved.get("updated_at"), (
        "users.updated_at is required"
    )
    assert datetime.fromisoformat(saved["updated_at"]) > datetime.fromisoformat(
        old["updated_at"]
    )


@pytest.mark.parametrize("field", ["user_id", "password_hash"])
def test_i3_1_2_invalid_edit_is_atomic(
    client, account, other_account, stored_user, field
):
    before = [stored_user(a.id) for a in (account, other_account)]
    data = {
        "username": "Forbidden",
        field: other_account.id if field == "user_id" else "replacement",
    }
    assert client.patch(
        "/api/profile", headers=account.headers, json=data
    ).status_code in (422, 403)
    assert [stored_user(a.id) for a in (account, other_account)] == before


@pytest.mark.parametrize("path", ["/api/profile", "/api/favorites"])
def test_i9_1_guest_cannot_read_private_data(client, account, path):
    result = client.get(path)
    assert result.status_code == 401 and {"username", "email", "heroes"}.isdisjoint(
        result.json()
    )
