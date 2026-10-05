from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)
from futbot_server.core.security import hash_password, verify_password
from futbot_server.models.club import Club, Lineup, LineupPlayer
from futbot_server.models.competition import League, LeagueMembership
from futbot_server.models.enums import LeagueStatus, LineupRole
from futbot_server.models.player import Player
from futbot_server.models.user import User
from futbot_server.schemas.friendlies import LineupInput
from futbot_server.schemas.league import (
    CreateLeagueRequest,
    LeagueDetailResponse,
    LeagueItemResponse,
    LeagueResponse,
    TeamDetailResponse,
)
from futbot_server.services.behaviors import get_club_from_user
from futbot_server.services.friendlies import validate_lineup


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


async def list_leagues(
    db: AsyncSession,
    q: str | None = None,
    page: int | None = None,
    page_size: int | None = None,
) -> list[LeagueItemResponse]:
    if page is not None and page < 1:
        raise BadRequestError(message="page debe ser mayor o igual a 1")
    if page_size is not None and page_size < 1:
        raise BadRequestError(message="pageSize debe ser mayor o igual a 1")

    leagues_query = (
        select(League)
        .options(selectinload(League.memberships))
        .where(League.status.in_([LeagueStatus.PENDING, LeagueStatus.IN_PROGRESS]))
        .order_by(League.created_at.desc(), League.id.asc())
    )

    leagues_result = await db.execute(leagues_query)
    leagues = leagues_result.scalars().all()

    if q and q.strip():
        search_term = q.strip().lower()

        filtered_leagues = []
        for league in leagues:
            if search_term in league.name.lower():
                filtered_leagues.append(league)

        leagues = filtered_leagues

    # default is 10 by convention with the rest of the endpoints
    if page_size is None:
        page_size = 10

    # return all items if page is not specified
    if page is None:
        paginated = leagues
    else:
        start = (page - 1) * page_size
        paginated = leagues[start : start + page_size]

    return [
        LeagueItemResponse(
            id=league.id,
            name=league.name,
            min_teams=league.min_teams,
            max_teams=league.max_teams,
            current_teams=len(league.memberships),
            match_duration=league.match_duration,
            is_private=league.is_private,
            status=league.status,
        )
        for league in paginated
    ]


async def quit_league(
    db: AsyncSession,
    league_id: str,
    user_id: str,
) -> None:
    if not league_id or not league_id.strip():
        raise NotFoundError(message="La liga no existe")

    league = await db.get(League, league_id.strip())
    if league is None:
        raise NotFoundError(message="La liga no existe")

    # get user_club for future checks
    user_club_query = await db.execute(select(Club).where(Club.owner_id == user_id))
    user_club = user_club_query.scalar_one_or_none()
    if user_club is None:
        raise NotFoundError(message="No tenes club, por lo que no estas participando en esta liga")

    membership_query = await db.execute(
        select(LeagueMembership).where(
            LeagueMembership.league_id == league.id,
            LeagueMembership.club_id == user_club.id,
        )
    )
    membership = membership_query.scalar_one_or_none()
    if membership is None:
        raise NotFoundError(message="No estas participando en esta liga")

    if league.status == LeagueStatus.IN_PROGRESS:
        raise BadRequestError(message="La liga ya inicio, no se puede abandonar")

    if league.host_club_id == user_club.id:
        raise UnauthorizedError(message="El dueño de la liga no puede abandonar la liga")

    if league.status == LeagueStatus.FINISHED:
        raise BadRequestError(message="La liga ya finalizo, no se puede abandonar")

    await db.delete(membership)
    await db.commit()


async def join_league_service(
    db: AsyncSession, league_id: str, user: User, lineup: LineupInput, password: str | None = None
) -> None:

    # Existe la liga
    league = await db.get(League, league_id)
    if league is None:
        raise NotFoundError(message="La liga no existe")

    # la contraseña es correcta, en caso de ser necesaria
    if league.is_private:
        if password is None:
            raise UnauthorizedError(message="La liga es privada, se requiere contraseña")

        if league.password_hash is None:
            raise UnauthorizedError(message="La liga es privada, debe tener contraseña")

        if not verify_password(password, league.password_hash):
            raise UnauthorizedError(message="Contraseña incorrecta")

    # Tiene club el usuario
    club = user.club
    if club is None:
        raise NotFoundError("Club no encontrado")

    # La liga acepta inscriptos por estado
    if league.status != LeagueStatus.PENDING:
        raise ConflictError(message="La liga ya empezó")

    # Me traigo los clubs que pertenecen a la liga
    get_clubs_ids = await db.execute(
        select(LeagueMembership.club_id).where(LeagueMembership.league_id == league.id)
    )
    enrolled_club_ids = get_clubs_ids.scalars().all()

    # La liga acepta inscriptos por cantidad de usuarios
    if len(enrolled_club_ids) >= league.max_teams:
        raise ConflictError(message="La liga está llena")

    # el club ya esta unido a esa liga
    if club.id in enrolled_club_ids:
        raise ConflictError(message="El club ya está inscripto")

    # el lineup es correcto
    if len(lineup.starters) != 3 or len(lineup.substitutes) != 3:
        raise ValidationError(
            message="La alineación debe tener exactamente 3 titulares y 3 suplentes"
        )

    if {s.order for s in lineup.starters} != {1, 2, 3}:
        raise ValidationError(message="El orden de los titulares debe ser 1, 2 y 3")

    starter_ids = [s.id for s in lineup.starters]
    all_player_ids = set(starter_ids + lineup.substitutes)
    if len(all_player_ids) != 6:
        raise ValidationError(message="Los jugadores no pueden repetirse en la alineación")

    players_query = select(Player).where(
        Player.id.in_(all_player_ids),
        Player.club_id == club.id,
        Player.is_active,
    )
    players = (await db.execute(players_query)).scalars().all()

    if len(players) != 6:
        raise ValidationError(
            message="Uno o más jugadores no pertenecen a tu club o están inactivos"
        )

    for player in players:
        if player.behavior_id is None:
            raise ValidationError(
                message=f"El jugador '{player.name}' no tiene un comportamiento asignado"
            )

    # persistir

    # Hago una copia del lineup para que no se modifique
    new_lineup = Lineup(positions=lineup.formation)
    db.add(new_lineup)
    await db.flush()  # Para conseguir id (no confirma transaccion)

    for starter in lineup.starters:
        db.add(
            LineupPlayer(
                lineup_id=new_lineup.id,
                player_id=starter.id,
                role=LineupRole.STARTER,
                order=starter.order,
            )
        )
    for order, sub_id in enumerate(lineup.substitutes, start=1):
        db.add(
            LineupPlayer(
                lineup_id=new_lineup.id,
                player_id=sub_id,
                role=LineupRole.SUBSTITUTE,
                order=order,
            )
        )

    db.add(
        LeagueMembership(
            league_id=league.id,
            club_id=club.id,
            lineup_id=new_lineup.id,
        )
    )

    await db.commit()


# -----------------------------------------
async def check_league_name(db: AsyncSession, name: str) -> None:
    result = await db.execute(select(League).where(League.name == name))
    if result.scalar_one_or_none() is not None:
        raise ConflictError("El nombre de la liga ya está en uso")


async def create_league(
    db: AsyncSession,
    data: CreateLeagueRequest,
    current_user: User,
) -> LeagueResponse:
    club = await get_club_from_user(db, current_user)

    await check_league_name(db, data.name)

    await validate_lineup(db, data.lineup, club)

    new_lineup = Lineup(positions=data.lineup.formation)
    db.add(new_lineup)
    await db.flush()

    for starter in data.lineup.starters:
        db.add(
            LineupPlayer(
                lineup_id=new_lineup.id,
                player_id=starter.id,
                role=LineupRole.STARTER,
                order=starter.order,
            )
        )

    for i, sub_id in enumerate(data.lineup.substitutes, start=1):
        db.add(
            LineupPlayer(
                lineup_id=new_lineup.id,
                player_id=sub_id,
                role=LineupRole.SUBSTITUTE,
                order=i,
            )
        )

    new_league = League(
        name=data.name,
        host_club_id=club.id,
        min_teams=data.min_teams,
        max_teams=data.max_teams,
        match_duration=data.match_duration,
        is_private=data.is_private,
        password_hash=hash_password(data.password) if data.password else None,
    )
    db.add(new_league)
    await db.flush()

    db.add(
        LeagueMembership(
            league_id=new_league.id,
            club_id=club.id,
            lineup_id=new_lineup.id,
        )
    )

    await db.commit()

    await db.refresh(new_league)
    return LeagueResponse.model_validate(new_league)
