from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import BadRequestError, NotFoundError
from futbot_server.models.club import Club
from futbot_server.models.competition import League, LeagueMembership
from futbot_server.models.user import User
from futbot_server.schemas.league import (
    LeagueDetailResponse,
    LineupInput,
    TeamDetailResponse,
)


async def get_league_detail(
    db: AsyncSession,
    league_id: str,
    current_user_id: str | None = None,
) -> LeagueDetailResponse:
    if not league_id or not league_id.strip():
        raise BadRequestError(message="El ID de la liga no puede estar vacío")

    league = await db.get(League, league_id.strip())
    if league is None:
        raise NotFoundError(message="La liga no existe")

    clubs_from_league = (
        select(Club)
        .join(LeagueMembership, LeagueMembership.club_id == Club.id)
        .where(LeagueMembership.league_id == league.id)
        .order_by(LeagueMembership.created_at.asc())
    )
    result = await db.execute(clubs_from_league)
    clubs = result.scalars().all()

    teams = [
        TeamDetailResponse(
            club_id=club.id,
            name=club.name,
            avatar_url=club.avatar_url,
        )
        for club in clubs
    ]

    return LeagueDetailResponse(
        id=league.id,
        name=league.name,
        match_duration=league.match_duration,
        min_teams=league.min_teams,
        max_teams=league.max_teams,
        current_teams=len(teams),
        is_private=league.is_private,
        status=league.status,
        host_club_id=league.host_club_id,
        teams=teams,
    )


# alias for backward compatibility
league_details = get_league_detail


async def join_league_service(
    db: AsyncSession, league_id: str, user: User, lineup: LineupInput, password: str | None = None
) -> None:

    # Existe la liga
    league = await db.get(League, league_id)
    if league is None:
        raise NotFoundError(message="La liga no existe")

    # Tiene club el usuario

    # La liga acepta inscriptos

    # el usuario ya esta unido a esa liga

    # la contraseña es correcta, en caso de ser necesaria

    # el lineup es correcto

    # persistir
    # (validar una ultima vez que la liga siga disponible y todo eso
    # que capaz entre que se hizo todo ya no se puede)


# POST /leagues/{id}/join
#
# Descripción:
# Une al usuario a una liga.
# Los jugadores deben tener un comportamiento asignado.
#
# Input:
# {
#     "password": "str (opt)",
#     "lineup": {...}
# }
#
# Output:
# 200 - OK
# 400 - Bad Request
# 401 - No autorizado / Contraseña incorrecta
# 404 - No encontrado
# 409 - Liga llena o ya empezó
# 422 - Lineup inválida o jugadores sin comportamiento
