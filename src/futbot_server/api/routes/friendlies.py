from fastapi import APIRouter, Depends, status

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
from futbot_server.schemas.friendlies import (
    FriendlyCreateRequest,
    FriendlyCreateResponse,
    FriendlyListDirection,
    FriendlyListFilter,
    FriendlyListResponse,
)
from futbot_server.services.friendlies import create_friendly_service, friendly_list_service

router = APIRouter(prefix="/friendlies", tags=["Amistosos"])


@router.post("", response_model=FriendlyCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_friendly(
    data: FriendlyCreateRequest,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> FriendlyCreateResponse:
    return await create_friendly_service(
        db=db,
        data=data,
        user=current_user,
    )


@router.get("/users/me", response_model=FriendlyListResponse, status_code=status.HTTP_200_OK)
async def list_of_friendlies(
    db: DbSessionDep,
    direction: FriendlyListDirection | None = None,
    status: FriendlyListFilter | None = None,
    page: int | None = None,
    pageSize: int | None = 10,
    current_user: User = Depends(get_current_user),
) -> FriendlyListResponse:
    return await friendly_list_service(
        db=db,
        user=current_user,
        status=status,
        page=page,
        pageSize=pageSize,
        direction=direction,
    )
