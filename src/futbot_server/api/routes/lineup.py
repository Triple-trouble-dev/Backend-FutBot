from fastapi import APIRouter, Depends

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
from futbot_server.schemas.lineup import LineupResponse, LineupUpdate
from futbot_server.services.lineup import update_club_lineup_service

router = APIRouter(prefix="/clubs/{id}/lineup", tags=["Lineup"])


@router.put("", response_model=LineupResponse, status_code=200)
async def update_club_lineup(
    id: str,
    data: LineupUpdate,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> LineupResponse:
    return await update_club_lineup_service(
        club_id=id,
        data=data,
        db=db,
        user=current_user,
    )
