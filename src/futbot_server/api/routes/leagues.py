from fastapi import APIRouter, Depends

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
from futbot_server.schemas.league import LeagueDetailResponse
from futbot_server.services.league import get_league_detail

router = APIRouter(prefix="/leagues", tags=["Ligas"])


@router.get("/{id}", response_model=LeagueDetailResponse, status_code=200)
async def get_league_detail_endpoint(
    id: str,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> LeagueDetailResponse:
    return await get_league_detail(
        db=db,
        league_id=id,
        current_user_id=current_user.id,
    )
