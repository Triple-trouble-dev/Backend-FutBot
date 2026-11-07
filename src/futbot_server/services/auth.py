from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import ConflictError, UnauthorizedError
from futbot_server.core.security import create_access_token, hash_password, verify_password
from futbot_server.models.user import User
from futbot_server.schemas.auth import UserLoginRequest, UserRegisterRequest


async def register_user(db: AsyncSession, data: UserRegisterRequest) -> str:
    result = await db.execute(select(User).where(User.username == data.username))
    # Extraer el dato que necesito (User o None), execute devuelve un obj Result
    existing_user = result.scalar_one_or_none()
    if existing_user is not None:
        raise ConflictError(message="El nombre de usuario ya está en uso")

    user = User(
        username=data.username,
        email=data.email,
        password_hash=hash_password(data.password),
    )

    db.add(user)
    await db.commit()
    # Para sincronizar los nuevos datos de las bbdd que nosotros no seteamos (pej id autoincr)
    await db.refresh(user)

    return create_access_token(str(user.id))


async def login_user(db: AsyncSession, data: UserLoginRequest) -> str:
    user = await db.scalar(select(User).where(User.username == data.username))

    if user is None:
        raise UnauthorizedError(message="Usuario o contraseña incorrectos")

    if verify_password(data.password, user.password_hash):
        token = create_access_token(str(user.id))
        return token

    raise UnauthorizedError(message="Usuario o contraseña incorrectos")
