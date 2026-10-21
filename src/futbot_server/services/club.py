from typing import BinaryIO

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from futbot_server.core.storage import upload_avatar
from futbot_server.models.club import Club, Lineup, LineupPlayer
from futbot_server.models.enums import LineupRole
from futbot_server.models.player import Player
from futbot_server.models.user import User
from futbot_server.schemas.club import (
    ClubCreate,
    GetLineupResponse,
    LineupStarterResponse,
    PlayerCreateRequest,
)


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


async def get_lineup_players(db: AsyncSession, club: Club, role: LineupRole) -> list[LineupPlayer]:

    lineup = select(LineupPlayer).where(LineupPlayer.lineup_id == club.lineup_id)
    filtered_lineup = lineup.where(LineupPlayer.role == role)

    if role == LineupRole.STARTER:
        filtered_lineup = filtered_lineup.order_by(LineupPlayer.order)

    result = await db.execute(filtered_lineup)
    return list(result.scalars().all())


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


async def get_lineup(db: AsyncSession, club_id: str, current_user: User) -> GetLineupResponse:
    club = await get_club_for_owner(db, club_id, current_user)
    lineup = await db.get(Lineup, club.lineup_id)

    # NO DEBERIA PASAR pero mypy se enoja
    if lineup is None:
        raise NotFoundError("Lineup no encontrado")
    formation_l = lineup.positions

    list_substitutes = await get_lineup_players(db, club, LineupRole.SUBSTITUTE)
    list_starters = await get_lineup_players(db, club, LineupRole.STARTER)

    starters_l = [
        LineupStarterResponse(id=player.player_id, order=player.order) for player in list_starters
    ]
    substitutes_l = []

    for lineup_player in list_substitutes:
        substitutes_l.append(lineup_player.player_id)
    return GetLineupResponse(formation=formation_l, starters=starters_l, substitutes=substitutes_l)
