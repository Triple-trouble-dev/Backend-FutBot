from fastapi import APIRouter, Depends, status

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.user import User
from futbot_server.schemas.users import OnboardingUpdateRequest, UserResponse, UserSearchResponse
from futbot_server.services.users import search_users, update_onboarding

router = APIRouter(prefix="/users", tags=["Usuarios"])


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
