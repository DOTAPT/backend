from fastapi.testclient import TestClient

from app.main import app


def test_web_preflight_and_auth_error():
    client = TestClient(app)
    origin = "http://localhost:8081"
    response = client.options(
        "/api/profile",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "authorization" in response.headers["access-control-allow-headers"].lower()

    response = client.get("/api/profile", headers={"Origin": origin})
    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == origin


def test_unlisted_origin_is_rejected():
    response = TestClient(app).options(
        "/api/profile",
        headers={
            "Origin": "https://unlisted.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers
