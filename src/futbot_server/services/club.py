from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import ConflictError
from futbot_server.models.club import Club
from futbot_server.models.user import User
from futbot_server.schemas.club import ClubCreate


async def create_club_service(
    db: AsyncSession,
    user: User,
    club_data: ClubCreate,
) -> Club:
    # El usuario ya tiene club? -> 409
    maybe_club = await db.execute(select(Club).where(Club.owner_id == user.id))
    if (
        maybe_club.scalar_one_or_none() is not None
    ):  # # Devuelve el Club encontrado, o None si no existe
        raise ConflictError(message="El usuario ya tiene un club")

    # Ya existe un club con ese nombre? -> 409
    maybe_club = await db.execute(select(Club).where(Club.name == club_data.name))
    if maybe_club.scalar_one_or_none() is not None:
        raise ConflictError(message="El nombre del club ya está en uso")

    # owner_id viene del usuario autenticado, lineup_id queda en NULL por defecto
    club = Club(
        owner_id=user.id,
        name=club_data.name,
        avatar_url=club_data.avatar_url,
        primary_color=club_data.primary_color,
        secondary_color=club_data.secondary_color,
    )
    db.add(club)  # Quiero guardar este club, pero no lo guarda todavia

    try:
        await db.commit()  # commit guarda definitivamente en la base de datos
    except IntegrityError:
        # Otra request creó el club o tomó el nombre entre el chequeo y el commit
        # (las constraints unique de la BD son la garantía final).
        await db.rollback()
        raise ConflictError(
            message="El usuario ya tiene un club o el nombre del club ya está en uso"
        ) from None

    await db.refresh(club)
    return club
