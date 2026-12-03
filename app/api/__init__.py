from fastapi import APIRouter

from app.api.v1 import accounts, game

router = APIRouter(prefix="/api")
router.include_router(accounts.router)
router.include_router(game.router)
