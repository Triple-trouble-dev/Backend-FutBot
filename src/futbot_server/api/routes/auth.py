from fastapi import APIRouter

from futbot_server.core.database import DbSessionDep
from futbot_server.schemas.auth import AuthResponse, UserLoginRequest, UserRegisterRequest
from futbot_server.services.auth import login_user, register_user

router = APIRouter(prefix="/auth", tags=["Autenticación"])


@router.post("/register", response_model=AuthResponse, status_code=201)
async def register(data: UserRegisterRequest, db: DbSessionDep) -> AuthResponse:
    token = await register_user(db, data)
    return AuthResponse(token=token)


@router.post("/login", response_model=AuthResponse, status_code=200)
async def login(data: UserLoginRequest, db: DbSessionDep) -> AuthResponse:
    token = await login_user(db, data)
    return AuthResponse(token=token)
