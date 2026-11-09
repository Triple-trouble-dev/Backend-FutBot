from fastapi import APIRouter, BackgroundTasks

from futbot_server.core.database import DbSessionDep
from futbot_server.core.security import RedisDep
from futbot_server.schemas.auth import AuthResponse, UserLoginRequest, UserRegisterRequest
from futbot_server.services.auth import (
    confirm_registration,
    login_user,
    register_user,
    resend_verification_code,
)

router = APIRouter(prefix="/auth", tags=["Autenticación"])


@router.post("/register", status_code=201)
async def register(
    data: UserRegisterRequest, db: DbSessionDep, redis: RedisDep, background_tasks: BackgroundTasks
) -> dict[str, str]:
    return await register_user(db, data, redis, background_tasks)


@router.post("/confirm-register")
async def api_confirm_register(
    user_id: str, code: str, db: DbSessionDep, redis: RedisDep
) -> AuthResponse:
    token = await confirm_registration(db, redis, user_id, code)
    return AuthResponse(token=token, is_verified=True, email=None)


@router.post("/login", response_model=AuthResponse, status_code=200)
async def login(
    data: UserLoginRequest, db: DbSessionDep, redis: RedisDep, background_tasks: BackgroundTasks
) -> AuthResponse:
    token = await login_user(db, data, redis, background_tasks)
    return token


@router.post("/resend-code", status_code=201)
async def resend_verification(
    email: str, db: DbSessionDep, redis: RedisDep, background_tasks: BackgroundTasks
) -> dict[str, str]:
    return await resend_verification_code(db, email, redis, background_tasks)
