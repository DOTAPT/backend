from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.api import router
from app.core.database import engine
from app.core.service.game import Game
from app.domain.errors import DomainError
from app.infrastructure.game_api import GameDataService
from app.settings import settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    try:
        async with (
            httpx.AsyncClient(base_url=settings.opendota_url, timeout=8) as http,
            Redis.from_url(
                settings.redis_url, socket_timeout=1, socket_connect_timeout=1
            ) as cache,
        ):
            app.state.game = Game(GameDataService(http, cache))
            yield
    finally:
        await engine.dispose()


app = FastAPI(title="DOTAPT", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(router)


@app.exception_handler(DomainError)
async def error(request: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        {"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]},
        status_code=422,
    )
