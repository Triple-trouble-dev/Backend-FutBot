from fastapi import APIRouter, Depends, File, Form, UploadFile, status

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.user import User
from futbot_server.schemas.users import (
    EditProfileResponse,
    OnboardingUpdateRequest,
    UserResponse,
    UserSearchResponse,
)
from futbot_server.services.users import (
    edit_profile,
    search_users,
    update_onboarding,
)

router = APIRouter(prefix="/users", tags=["Usuarios"])


# Deuda tecnica: codigos http en vez de los nuestros
@router.get("/me", response_model=UserResponse, status_code=status.HTTP_200_OK)
async def get_me(current_user: User = Depends(get_current_user)) -> User:
    return current_user


@router.get("", response_model=UserSearchResponse, status_code=status.HTTP_200_OK)
async def search_users_endpoint(
    db: DbSessionDep,
    q: str,
    page: int | None,
    page_size: int | None,
    current_user: User = Depends(get_current_user),
) -> UserSearchResponse:
    return await search_users(
        db,
        current_user_id=current_user.id,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.patch("/onboarding", response_model=UserResponse, status_code=status.HTTP_200_OK)
async def update_onboarding_endpoint(
    request: OnboardingUpdateRequest,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> User:
    updated_user = await update_onboarding(db, current_user.id, request.status)

    if not updated_user:
        raise NotFoundError(message="Usuario no encontrado")

    return updated_user


# Editar avatar y url

# `PATCH /users/me`
# Descripción: Modifica el nombre de usuario y/o el avatar del club del
# usuario logueado.
# Input:`multipart/form-data`: `username` (str, opt), `avatar` (archivo, opt).
# Al menos uno es requerido.
# Output:`200` OK `{"username": "str", "avatar_url": "str"}`| `400`
# (Bad Request) | `401` (No autorizado) | `404` (Usuario no encontrado /
# sin club) | `422` (Datos inválidos / nombre de usuario en uso)


# Se usa multypart form data para poder enviar el archivo de avatar
@router.patch("/me", status_code=200, response_model=EditProfileResponse)
async def edit_profile_endpoint(
    db: DbSessionDep,
    username: str | None = Form(None),
    avatar: UploadFile | None = File(None),
    current_user: User = Depends(get_current_user),
) -> EditProfileResponse:
    response = await edit_profile(
        db=db,
        user=current_user,
        new_username=username,
        new_avatar=avatar,
    )
    return response
