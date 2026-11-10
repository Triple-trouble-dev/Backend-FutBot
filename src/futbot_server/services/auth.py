from fastapi import BackgroundTasks
from redis.asyncio import Redis
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.email import send_password_reset_email, send_verification_email
from futbot_server.core.exceptions import ConflictError, NotFoundError, UnauthorizedError
from futbot_server.core.security import (
    create_access_token,
    generate_verification_code,
    hash_password,
    save_password_reset_code,
    save_register_code,
    validate_password_reset_code,
    validate_register_code,
    verify_password,
)
from futbot_server.models.enums import OnboardingState
from futbot_server.models.user import User
from futbot_server.schemas.auth import AuthResponse, UserLoginRequest, UserRegisterRequest


async def register_user(
    db: AsyncSession, data: UserRegisterRequest, redis: Redis, background_tasks: BackgroundTasks
) -> dict[str, str]:
    result = await db.execute(
        select(User).where(or_(User.username == data.username, User.email == data.email))
    )
    # Extraer el dato que necesito (User o None), execute devuelve un obj Result
    existing_user = result.scalar_one_or_none()

    if existing_user is not None:
        if existing_user.username == data.username:
            raise ConflictError(message="El nombre de usuario ya está en uso")

        if existing_user.email == data.email:
            raise ConflictError(message="El email ya está en uso")

    user = User(
        username=data.username,
        email=data.email,
        password_hash=hash_password(data.password),
    )

    db.add(user)
    user.onboarding_status = OnboardingState.PENDING_VERIFICATION
    await db.commit()
    await db.refresh(user)

    code = generate_verification_code()
    await save_register_code(redis, str(user.id), code)

    background_tasks.add_task(send_verification_email, data.email, code)

    return {"message": "Código de verificación enviado", "user_id": str(user.id)}


async def confirm_registration(db: AsyncSession, redis: Redis, user_id: str, code: str) -> str:
    is_valid = await validate_register_code(redis, user_id, code)
    if not is_valid:
        raise UnauthorizedError(message="Código inválido o expirado")

    user = await db.get(User, user_id)
    if user is None:
        raise NotFoundError(message="Usuario no encontrado")

    user.onboarding_status = OnboardingState.CLUB
    await db.commit()

    return create_access_token(str(user.id))


async def login_user(
    db: AsyncSession, data: UserLoginRequest, redis: Redis, background_tasks: BackgroundTasks
) -> AuthResponse:
    user = await db.scalar(select(User).where(User.username == data.username))

    if user is None:
        raise UnauthorizedError(message="Usuario o contraseña incorrectos")

    if verify_password(data.password, user.password_hash):
        if user.onboarding_status == OnboardingState.PENDING_VERIFICATION:
            response = await resend_verification_code(db, user.email, redis, background_tasks)
            return AuthResponse(is_verified=False, email=user.email, token=response["user_id"])
        else:
            token = create_access_token(str(user.id))
            return AuthResponse(is_verified=True, email=user.email, token=token)

    raise UnauthorizedError(message="Usuario o contraseña incorrectos")


async def resend_verification_code(
    db: AsyncSession, email: str, redis: Redis, background_tasks: BackgroundTasks
) -> dict[str, str]:
    # Buscar al usuario por email
    user = await db.scalar(select(User).where(User.email == email))

    if user is None:
        raise NotFoundError(message="Usuario no encontrado")

    if user.onboarding_status != OnboardingState.PENDING_VERIFICATION:
        raise ConflictError(message="El usuario ya se encuentra verificado")

    # Generar, guardar y enviar el nuevo código
    code = generate_verification_code()
    await save_register_code(redis, str(user.id), code)
    background_tasks.add_task(send_verification_email, user.email, code)

    return {"message": "Código de verificación enviado", "user_id": str(user.id)}


async def request_password_reset(
    db: AsyncSession, email: str, redis: Redis, background_tasks: BackgroundTasks
) -> dict[str, str]:
    user = await db.scalar(select(User).where(User.email == email))

    if user is None:
        raise NotFoundError(message="Usuario no encontrado")

    code = generate_verification_code()
    await save_password_reset_code(redis, email, code)
    background_tasks.add_task(send_password_reset_email, email, code)

    return {"message": "Código de recuperación enviado"}


async def reset_password(
    db: AsyncSession, redis: Redis, email: str, code: str, new_password: str
) -> dict[str, str]:
    is_valid = await validate_password_reset_code(redis, email, code)
    if not is_valid:
        raise UnauthorizedError(message="Código inválido o expirado")

    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        raise NotFoundError(message="Usuario no encontrado")

    # Hashear la nueva contraseña y actualizar el usuario
    user.password_hash = hash_password(new_password)
    await db.commit()

    return {"message": "Contraseña actualizada exitosamente"}
