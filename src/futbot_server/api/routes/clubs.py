from fastapi import APIRouter, Depends

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
from futbot_server.schemas.club import PlayerCreateRequest, PlayerCreateResponse, ClubCreate
from futbot_server.services.club import create_player, create_club_service

router = APIRouter(prefix="/clubs", tags=["Clubes"])


@router.post("", status_code=201, response_model=None)
async def create_club(
    club_data: ClubCreate,
    db: DbSessionDep,
    user_from_token: User = Depends(get_current_user),
) -> None:
    await create_club_service(db=db, user=user_from_token, club_data=club_data)
    
@router.post("/{id}/players", response_model=PlayerCreateResponse, status_code=201)
async def create_player_endpoint(
    data: PlayerCreateRequest,
    db: DbSessionDep,
    id: str,
    current_user: User = Depends(get_current_user),
) -> PlayerCreateResponse:
    new_player = await create_player(db, data, id, current_user)

    return PlayerCreateResponse.model_validate(new_player)
