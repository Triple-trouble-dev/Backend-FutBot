from fastapi import APIRouter, Depends, status

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
from futbot_server.schemas.friendlies import (
    FriendlyCreateRequest,
    FriendlyCreateResponse,
    ResolveFriendlyRequest,
    ResolveFriendlyResponse,
)
from futbot_server.services.friendlies import create_friendly_service, resolve_friendly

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


# ------------------------------------------
# Aceptar-rechazar amistoso ----------------
# ------------------------------------------
@router.patch(
    "/{invite_id}", response_model=ResolveFriendlyResponse, status_code=status.HTTP_200_OK
)
async def resolve_friendly_endpoint(
    invite_id: str,
    body: ResolveFriendlyRequest,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> ResolveFriendlyResponse:
    friendly = await resolve_friendly(db, invite_id, body, current_user)
    return friendly
