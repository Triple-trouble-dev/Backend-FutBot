from typing import BinaryIO

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from futbot_server.core.storage import upload_avatar
from futbot_server.models.club import Club
from futbot_server.models.player import Player
from futbot_server.models.user import User
from futbot_server.schemas.club import ClubCreate, PlayerCreateRequest


# funcs aux --------------------------------
async def get_club_for_owner(db: AsyncSession, club_id: str, current_user: User) -> Club:
    club = await db.get(Club, club_id)
    if club is None:
        raise NotFoundError("Club no encontrado")

    if current_user.id != club.owner_id:
        raise ForbiddenError("No es el dueño del club")

    return club


async def check_unique_number_player(db: AsyncSession, club_id: str, player_number: int) -> bool:
    result = await db.execute(
        select(Player).where(Player.club_id == club_id).where(Player.number == player_number)
    )
    existing_player = result.scalar_one_or_none()

    return existing_player is None


# fin -------------------------------------


async def create_player(
    db: AsyncSession, data: PlayerCreateRequest, club_id: str, current_user: User
) -> Player:
    get_club = await get_club_for_owner(db, club_id, current_user)
    unique_player = await check_unique_number_player(db, get_club.id, data.number)

    if not unique_player:
        raise ConflictError("El número elegido se encuentra en uso")

    new_player = Player(
        name=data.name,
        club_id=get_club.id,
        number=data.number,
        power=data.power,
        agility=data.agility,
        control=data.control,
        speed=data.speed,
        strength=data.strength,
        is_active=True,
    )

    db.add(new_player)
    await db.commit()
    await db.refresh(new_player)

    return new_player


# ----------------------------------------------------------------


async def create_club_service(
    db: AsyncSession,
    user: User,
    club_data: ClubCreate,
    avatar_file: BinaryIO,
    avatar_content_type: str,
    avatar_filename: str,
) -> Club:
    maybe_club = await db.execute(select(Club).where(Club.owner_id == user.id))
    if maybe_club.scalar_one_or_none() is not None:
        raise ConflictError(message="El usuario ya tiene un club")

    maybe_club = await db.execute(select(Club).where(Club.name == club_data.name))
    if maybe_club.scalar_one_or_none() is not None:
        raise ConflictError(message="El nombre del club ya está en uso")

    avatar_url = await upload_avatar(avatar_file, avatar_content_type, avatar_filename)

    club = Club(
        owner_id=user.id,
        name=club_data.name,
        avatar_url=avatar_url,
        primary_color=club_data.primary_color,
        secondary_color=club_data.secondary_color,
    )
    db.add(club)

    await db.commit()
    await db.rollback()
    await db.refresh(club)
    return club
