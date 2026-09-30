from fastapi import APIRouter, Depends

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.club import Club
from futbot_server.models.user import User
from futbot_server.schemas.club import ClubCreate, ClubResponse
from futbot_server.services.club import create_club_service

router = APIRouter(prefix="/clubs", tags=["Clubes"])


@router.post("", status_code=201, response_model=ClubResponse)
async def create_club(
    club_data: ClubCreate,
    db: DbSessionDep,
    user_from_token: User = Depends(get_current_user),
) -> Club:
    return await create_club_service(
        db=db,
        user=user_from_token,
        club_data=club_data,
    )
