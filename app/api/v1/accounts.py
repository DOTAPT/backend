from fastapi import APIRouter

from app.core.di.annotated import AccountDep, Active
from app.domain.schemas import (
    Access,
    Login,
    Profile,
    Refresh,
    Register,
    Registered,
    Rename,
    Tokens,
)
from app.infrastructure.auth import issue_access

router = APIRouter(tags=["Accounts"])


@router.post("/auth/register", status_code=201)
async def register(data: Register, service: AccountDep) -> Registered:
    user = await service.register(data)
    return Registered(user_id=user.id, message="Account created")


@router.post("/auth/login")
async def login(data: Login, service: AccountDep) -> Tokens:
    return await service.login(data)


@router.post("/auth/refresh")
async def refresh(data: Refresh, service: AccountDep) -> Access:
    return issue_access(
        await service.session(data.refresh_token.get_secret_value(), "refresh")
    )


@router.get("/auth/session")
async def session(active: Active) -> dict[str, bool | int]:
    return {"valid": True, "user_id": active.user_id}


@router.post("/auth/logout")
async def logout(active: Active, service: AccountDep) -> dict[str, bool]:
    await service.logout(active)
    return {"success": True}


@router.get("/profile")
async def profile(active: Active, service: AccountDep) -> Profile:
    return Profile.model_validate(
        await service.profile(active.user_id), from_attributes=True
    )


@router.patch("/profile")
async def rename(data: Rename, active: Active, service: AccountDep) -> Profile:
    return Profile.model_validate(
        await service.profile(active.user_id, data.username), from_attributes=True
    )
