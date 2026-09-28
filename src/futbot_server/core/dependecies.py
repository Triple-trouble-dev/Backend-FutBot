import jwt  

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import AsyncSession

from futbot_server.core.database import get_db_session
from futbot_server.models import User
from futbot_server.core.security import decode_access_token
from futbot_server.core.exceptions import UnauthorizedError

oauth_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login") 

async def get_current_user(
    token: str = Depends(oauth_scheme),
    db: AsyncSession = Depends(get_db_session)
) -> User:
    try: 
        user_id = decode_access_token(token)
    except (jwt.PyJWTError, KeyError):
        raise UnauthorizedError("Token inválido o expirado.")
    user = await db.get(User, user_id)

    if (user is None):
        raise UnauthorizedError("Token inválido o expirado.")

    return user

