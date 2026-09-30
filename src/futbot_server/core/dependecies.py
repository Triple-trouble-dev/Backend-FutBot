import jwt
from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from futbot_server.core.database import get_db_session
from futbot_server.core.exceptions import UnauthorizedError
from futbot_server.core.security import decode_access_token
from futbot_server.models import User

oauth_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


async def get_current_user(
    token: str = Depends(oauth_scheme), db: AsyncSession = Depends(get_db_session)
) -> User:
    try:
        payload = decode_access_token(token)
        user_id = payload["sub"]
    except (jwt.PyJWTError, KeyError):
        raise UnauthorizedError("Token inválido o expirado.") from None

    user = await db.get(User, user_id, options=[joinedload(User.club)])

    if user is None:
        raise UnauthorizedError("Token inválido o expirado.") from None

    return user
