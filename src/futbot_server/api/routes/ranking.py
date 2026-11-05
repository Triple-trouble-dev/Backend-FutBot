from fastapi import APIRouter, Depends

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models import User
from futbot_server.schemas.ranking import RankingPaginatedResponse
from futbot_server.services.ranking import get_global_ranking_endpoint

router = APIRouter(prefix="/ranking", tags=["Ranking Global"])


@router.get("/global", response_model=RankingPaginatedResponse, status_code=200)
async def get_global_ranking(
    db: DbSessionDep,
    q: str | None = None,
    page: int | None = None,
    page_size: int | None = None,
    current_user: User = Depends(get_current_user),
) -> RankingPaginatedResponse:
    return await get_global_ranking_endpoint(
        db=db,
        q=q,
        page=page,
        page_size=page_size,
        user=current_user,
    )
