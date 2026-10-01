from fastapi import APIRouter, Depends, Query, status

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models import User
from futbot_server.schemas.friends import FriendSearchResponse
from futbot_server.services.friends import search_friends

router = APIRouter(prefix="/friends", tags=["Amigos"])


@router.get("", response_model=FriendSearchResponse, status_code=status.HTTP_200_OK)
async def list_friends(
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
    q: str | None = None,
    page: int | None = None,
    page_size: int | None = Query(None, alias="pageSize"),
) -> FriendSearchResponse:
    return await search_friends(db, current_user.id, q, page, page_size)


# q y page: None por default (sin Query())
# porque su nombre en la URL coincide con el de Python;
# page_size usa Query(alias=...) porque en la URL es "pageSize"
# (camelCase) pero en Python es "page_size".
