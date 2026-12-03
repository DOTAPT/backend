"""Run against a dedicated migrated PostgreSQL database and Redis."""

from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app


def test_account_lifecycle():
    name = uuid4().hex
    data = {
        "email": f"{name}@example.org",
        "username": name,
        "password": "test-password-23",
    }
    with TestClient(app) as client:
        assert client.post("/api/auth/register", json=data).status_code == 201
        assert client.post("/api/auth/register", json=data).status_code == 409
        pair = client.post(
            "/api/auth/login",
            json={"email": data["email"], "password": data["password"]},
        ).json()
        headers = {"Authorization": "Bearer " + pair["access_token"]}
        assert client.get("/api/auth/session", headers=headers).json()["valid"]
        assert (
            client.patch(
                "/api/profile", headers=headers, json={"username": name + "x"}
            ).json()["email"]
            == data["email"]
        )
        refresh = {"refresh_token": pair["refresh_token"]}
        assert client.post("/api/auth/refresh", json=refresh).status_code == 200
        assert (
            client.post(
                "/api/auth/refresh", json={"refresh_token": pair["access_token"]}
            ).status_code
            == 401
        )
        assert client.get("/api/favorites", headers=headers).json() == {"heroes": []}
        assert client.post("/api/auth/logout", headers=headers).status_code == 200
        assert client.get("/api/profile", headers=headers).status_code == 401
        assert client.post("/api/auth/refresh", json=refresh).status_code == 401
        assert (
            client.get(
                "/api/profile", headers={"Authorization": "Bearer invalid"}
            ).status_code
            == 401
        )
