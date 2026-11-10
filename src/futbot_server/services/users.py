from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.dependecies import calculate_pagination, get_club_from_user
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    ValidationError,
)
from futbot_server.core.storage import (
    ALLOWED_CONTENT_TYPES,
    MAX_AVATAR_SIZE_BYTES,
    upload_avatar,
)
from futbot_server.models import User
from futbot_server.models.enums import OnboardingState
from futbot_server.schemas.users import (
    EditProfileResponse,
    UserSearchItem,
    UserSearchResponse,
)

# Mismo maximo y minimo que se usa al registrar usuario en auth.py
USERNAME_MIN_LENGHT = 2
USERNAME_MAX_LENGHT = 30


async def search_users(
    db: AsyncSession, current_user_id: str, q: str, page: int | None, page_size: int | None
) -> UserSearchResponse:
    filter_users = (
        User.id != current_user_id,
        User.username.icontains(q, autoescape=True),
    )
    query = select(User).where(*filter_users).order_by(User.username, User.id)

    number_users = await db.scalar(select(func.count()).select_from(User).where(*filter_users))
    if number_users is None:
        number_users = 0

    calc = calculate_pagination(page, page_size, number_users)

    result = await db.scalars(query.offset(calc.offset).limit(calc.page_size))
    users = result.all()

    return UserSearchResponse(
        items=[UserSearchItem.model_validate(user) for user in users],
        total_pages=calc.total_pages,
    )


async def update_onboarding(db: AsyncSession, user_id: str, status: OnboardingState) -> User | None:
    user = await db.get(User, user_id)

    if user:
        user.onboarding_status = status
        await db.commit()
        await db.refresh(user)

    return user


async def edit_profile(
    db: AsyncSession, user: User, new_username: str | None, new_avatar: UploadFile | None
) -> EditProfileResponse:

    # al menos un campo
    if new_username is None and new_avatar is None:
        raise BadRequestError("Al menos uno de los campos debe ser no nulo")

    club = await get_club_from_user(db, user)

    # Validar username
    if new_username is not None:
        new_username = new_username.strip()
        if not (USERNAME_MIN_LENGHT <= len(new_username) <= USERNAME_MAX_LENGHT):
            raise ValidationError("El nombre es demasiado grande o demasiado chico")

        # Valido que no lo este usando el mismo usuario o algun otro
        if new_username == user.username:
            raise ConflictError("El nombre al que intenta cambiar es su nombre")

        name_taken = (
            await db.execute(
                select(User.username).where(User.username == new_username, User.id != user.id)
            )
        ).scalar_one_or_none()

        if name_taken is not None:
            raise ConflictError("El nombre ya esta en uso")

    # Validar avatar
    if new_avatar is not None:
        if new_avatar.content_type not in ALLOWED_CONTENT_TYPES:
            raise ValidationError("El avatar debe ser PNG, JPEG o WEBP")

        contents = await new_avatar.read()
        if len(contents) > MAX_AVATAR_SIZE_BYTES:
            raise ValidationError("El avatar es demasiado grande")
        await new_avatar.seek(0)  # read deja el cursor al final, esto lo vuelve al inicio

    # Aplico cambios: todos al final que es mas facil para los tests
    if new_avatar is not None:
        club.avatar_url = await upload_avatar(
            new_avatar.file,
            new_avatar.content_type or "application/octet-stream",
            new_avatar.filename or "avatar.png",
        )

    if new_username is not None:
        user.username = new_username

    # Puedo tener race condition si un club se agarro el mismo nombre, manejo:

    try:
        await db.commit()  # si falla por restriccion bd
    except IntegrityError:
        await db.rollback()
        raise ConflictError("El nombre de usuario ya esta en uso") from None

    res = EditProfileResponse(username=user.username, avatar_url=club.avatar_url)

    return res
