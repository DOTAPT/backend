from app.api import router
from fastapi import FastAPI


def test_b26_game_reference_routes_are_read_only():
    """Б26: проверяем объявленные операции API для игровых справочников."""
    app = FastAPI()
    app.include_router(router)
    prefixes = ("/api/heroes", "/api/builds", "/api/patches")
    paths = {
        p: methods
        for p, methods in app.openapi()["paths"].items()
        if p.startswith(prefixes)
    }
    assert {"/api/heroes", "/api/builds/{build_id}", "/api/patches"} <= paths.keys()
    for path, methods in paths.items():
        assert not {"put", "post", "patch", "delete"}.intersection(methods), path
