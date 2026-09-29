from fastapi import APIRouter, Depends, Query

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
from futbot_server.schemas.behaviors import PaginatedBehaviorResponse
from futbot_server.services.behaviors import list_behaviors_service

router = APIRouter(prefix="/behaviors", tags=["Comportamientos"])


@router.get("", response_model=PaginatedBehaviorResponse, status_code=200)
async def list_behaviors(
    db: DbSessionDep,
    q: str | None = None,
    page: int = 1,
    page_size: int = Query(default=10, alias="pageSize"),
    current_user: User = Depends(get_current_user),
) -> PaginatedBehaviorResponse:
    return await list_behaviors_service(
        db=db,
        page=page,
        page_size=page_size,
        q=q,
        user=current_user,
    )
