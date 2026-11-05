import math
from dataclasses import dataclass

import jwt
from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from futbot_server.core.database import get_db_session
from futbot_server.core.exceptions import (
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)
from futbot_server.core.security import decode_access_token
from futbot_server.models import Club, Match, User
from futbot_server.models.behavior import DTBehavior
from futbot_server.models.club import LineupPlayer
from futbot_server.models.enums import LineupRole, MatchStatus
from futbot_server.models.player import Player
from futbot_server.schemas.lineup import LineupSchema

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


async def validate_lineup(db: AsyncSession, lineup: LineupSchema, club: Club) -> None:
    if len(lineup.starters) != 3 or len(lineup.substitutes) != 3:
        raise ValidationError(
            message="La alineación debe tener exactamente 3 titulares y 3 suplentes"
        )

    if {s.order for s in lineup.starters} != {1, 2, 3}:
        raise ValidationError(message="El orden de los titulares debe ser 1, 2 y 3")

    all_ids_players = [s.id for s in lineup.starters] + lineup.substitutes

    # con set los duplicados desaparecen
    # no deberia pasar pero por si las moscas
    if len(all_ids_players) != len(set(all_ids_players)):
        raise ValidationError("Hay jugadores repetidos en la alineación")

    result = await db.execute(
        select(Player).where(
            Player.id.in_(all_ids_players), Player.club_id == club.id, Player.is_active
        )
    )
    players = result.scalars().all()

    if len(players) != len(all_ids_players):
        raise ValidationError(
            "Algunos jugadores de la alineación no existen o no pertenecen a tu club"
        )

    for player in players:
        if player.behavior_id is None:
            raise ValidationError(
                message=f"El jugador '{player.name}' no tiene un comportamiento asignado"
            )


# ------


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


# -----


async def currently_playing_a_match(db: AsyncSession, club: Club) -> bool:
    matches_in_course = await db.execute(
        select(Match)
        .where(
            and_(
                or_(Match.home_club_id == club.id, Match.away_club_id == club.id),
                Match.status == MatchStatus.IN_PROGRESS,
            )
        )
        .limit(1)
    )
    if matches_in_course.scalar_one_or_none() is not None:
        return True
    else:
        return False


# ----


# ----------Auxiliar para dt------------------
async def get_match_dt_behaviors(
    db: AsyncSession, home_club_id: str, away_club_id: str
) -> dict[str, str]:
    # 1. Buscamos ambos DTBehaviors en una sola consulta
    stmt = select(DTBehavior).where(DTBehavior.club_id.in_([home_club_id, away_club_id]))
    result = await db.execute(stmt)
    dt_behaviors = result.scalars().all()

    # 2. Inicializamos el diccionario (puedes poner un string vacío por si un club no tiene DT)
    dt_codes: dict[str, str] = {"home": "", "away": ""}

    # 3. Llenamos el diccionario verificando a qué club pertenece cada código
    for dtb in dt_behaviors:
        if dtb.club_id == home_club_id:
            dt_codes["home"] = dtb.code
        elif dtb.club_id == away_club_id:
            dt_codes["away"] = dtb.code

    return dt_codes
