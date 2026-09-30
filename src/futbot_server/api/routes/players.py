from fastapi import APIRouter, Depends, Query

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
from futbot_server.schemas.players import PlayerListResponse, PlayerResponse
from futbot_server.services.players import get_player_service, list_club_players_service

# Sin prefix: este router cubre /clubs/{id}/players y /players/{id}
router = APIRouter(tags=["Jugadores"])


@router.get(
    "/clubs/{id}/players",
    response_model=PlayerListResponse,
    response_model_exclude_none=True,  # omite behavior_id cuando no es el dueño
    status_code=200,
)
async def list_club_players(
    id: str,
    db: DbSessionDep,
    q: str | None = None,
    # query sirve para configurar parametros que vienen en la url
    page: int = Query(default=1, ge=1),  # que pagina quiero obtener
    pageSize: int = Query(default=50, ge=1, le=100),  # Cuantos jugadores entran por pagina
    current_user: User = Depends(get_current_user),
) -> PlayerListResponse:
    return await list_club_players_service(
        db=db,
        club_id=id,
        user=current_user,
        q=q,
        page=page,
        page_size=pageSize,
    )


@router.get(
    "/players/{id}",
    response_model=PlayerResponse,
    response_model_exclude_none=True,  # omite behavior_id cuando no es el dueño
    status_code=200,
)
async def get_player(
    id: str,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> PlayerResponse:
    return await get_player_service(db=db, player_id=id, user=current_user)
