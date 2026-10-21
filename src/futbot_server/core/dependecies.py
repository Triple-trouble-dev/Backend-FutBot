import math
from dataclasses import dataclass

import jwt
from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from futbot_server.core.database import get_db_session
from futbot_server.core.exceptions import (
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from futbot_server.core.security import decode_access_token
from futbot_server.models import Club, User
from futbot_server.models.club import LineupPlayer
from futbot_server.models.enums import LineupRole
from futbot_server.models.player import Player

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


# ----------------------------------------------------------------------------
# con @dataclass, python genera automáticamente el método __init__ y
# otros métodos útiles como __repr__, __eq__, etc ().
@dataclass
class PageCalc:
    offset: int
    page_size: int
    total_pages: int


def calculate_pagination(page: int | None, page_size: int | None, total_items: int) -> PageCalc:
    # Calcula offset, page_size efectivo y total_pages.
    if page_size is not None:
        safe_page_size = page_size
    else:
        safe_page_size = 10

    if page is None:
        if total_items != 0:
            effective_page_size = total_items
        else:
            effective_page_size = 1
        return PageCalc(offset=0, page_size=effective_page_size, total_pages=1)

    offset = (page - 1) * safe_page_size

    if total_items > 0:
        total_pages = math.ceil(total_items / safe_page_size)
    else:
        total_pages = 1

    return PageCalc(offset=offset, page_size=safe_page_size, total_pages=total_pages)


async def get_club_for_owner(db: AsyncSession, club_id: str, current_user: User) -> Club:
    club = await db.get(Club, club_id)
    if club is None:
        raise NotFoundError("Club no encontrado")

    if current_user.id != club.owner_id:
        raise ForbiddenError("No es el dueño del club")

    return club


async def get_club_from_user(db: AsyncSession, current_user: User) -> Club:
    result = await db.execute(select(Club).where(Club.owner_id == current_user.id))
    club = result.scalar_one_or_none()
    if club is None:
        raise NotFoundError("Club no encontrado")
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
