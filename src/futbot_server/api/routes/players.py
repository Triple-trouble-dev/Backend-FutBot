from fastapi import APIRouter, Depends

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
from futbot_server.schemas.players import PlayerBehaviorUpdateRequest, PlayerResponse
from futbot_server.services.players import get_players_by_id, update_behavior

router = APIRouter(prefix="/players", tags=["Jugadores"])


@router.put("/{id}/behavior", response_model=PlayerResponse, status_code=200)
async def change_behavior(
    data: PlayerBehaviorUpdateRequest,
    db: DbSessionDep,
    id: str,
    current_user: User = Depends(get_current_user),
) -> PlayerResponse:
    player_update = await update_behavior(data.behavior_id, db, id, current_user)

    return PlayerResponse.model_validate(player_update)
    # retornar player_update está mal porque nos es tipo PlayerResponse


@router.get("/{id}", response_model=PlayerResponse, status_code=200)
async def get_player_by_id_endpoint(
    db: DbSessionDep,
    id: str,
    current_user: User = Depends(get_current_user),
) -> PlayerResponse:
    player = await get_players_by_id(db, id, current_user)
    return PlayerResponse.model_validate(player)
