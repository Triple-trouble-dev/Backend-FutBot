from fastapi import APIRouter, Depends, status

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.enums import RequestStatus
from futbot_server.models.user import User
from futbot_server.schemas.inbox import PaginatedInboxResponse
from futbot_server.services.inbox import list_inbox_service

router = APIRouter(prefix="/inbox", tags=["Inbox"])


@router.get("", response_model=PaginatedInboxResponse, status_code=status.HTTP_200_OK)
async def list_inbox(
    db: DbSessionDep,
    status: RequestStatus | None = None,
    page: int | None = None,
    pageSize: int | None = 10,
    current_user: User = Depends(get_current_user),
) -> PaginatedInboxResponse:
    return await list_inbox_service(
        db=db,
        status=status,
        page=page,
        pageSize=pageSize,
        user=current_user,
    )
