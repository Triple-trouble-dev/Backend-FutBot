from fastapi import APIRouter, Depends, status

from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
from futbot_server.schemas.users import UserResponse

router = APIRouter(prefix="/users", tags=["Usuarios"])


@router.get("/me", response_model=UserResponse, status_code=status.HTTP_200_OK)
async def get_me(current_user: User = Depends(get_current_user)) -> User:
    return current_user
