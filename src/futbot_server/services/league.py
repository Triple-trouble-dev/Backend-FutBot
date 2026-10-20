import random

from fastapi.logger import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.dependecies import calculate_pagination, get_club_from_user
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)
from futbot_server.core.security import hash_password, verify_password
from futbot_server.models.club import Club, Lineup, LineupPlayer
from futbot_server.models.competition import League, LeagueMembership, Match
from futbot_server.models.enums import LeagueStatus, LineupRole, MatchStatus, MatchType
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

    pagecalc = calculate_pagination(page, page_size, len(leagues))

    paginated = leagues[pagecalc.offset : pagecalc.offset + pagecalc.page_size]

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

    if league.max_teams == len(enrolled_club_ids) + 1:
        try:
            await start_league_service(db, league.id)
        except Exception:
            logger.exception(
                "Falló el auto-start de la liga %s tras completarse el cupo", league.id
            )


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


# ------------------------------------------
async def start_league_as_host_service(
    db: AsyncSession, league_id: str, current_user: User
) -> None:
    # para la solicitud del usuario
    league = await db.get(League, league_id)

    if league is None:
        raise NotFoundError(message="La liga no existe")

    if current_user.club is None or league.host_club_id != current_user.club.id:
        raise ForbiddenError(message="No tienes permiso para iniciar la liga")

    await start_league_service(db, league_id)


# ------------------------------------------
async def start_league_service(db: AsyncSession, league_id: str) -> None:
    # para la solicitud del sistema, cuando se llena la liga (esta peticion "la hace el club")
    league = await db.get(League, league_id, with_for_update=True)

    if league is None:
        raise NotFoundError(message="La liga no existe")

    if league.status != LeagueStatus.PENDING:
        raise ConflictError(message="La liga ya ha comenzado o finalizado")

    memberships = (
        (await db.execute(select(LeagueMembership).where(LeagueMembership.league_id == league_id)))
        .scalars()
        .all()
    )
    # all pasa de iterable a lista.

    if len(memberships) < 3:
        raise ConflictError("No hay suficientes clubes inscriptos")

    club_ids = [m.club_id for m in memberships]

    # {clave: valor for elemento in iterable}
    lineup_by_club_id = {m.club_id: m.lineup_id for m in memberships}

    # desordena aleatoriamente los clubes de la lista, asi el fixture no es predecible
    random.shuffle(club_ids)
    rounds = generate_fixture(club_ids)
    matches_to_create = []

    round_number = 1
    for matches in rounds:
        for home_id, away_id in matches:
            matches_to_create.append(
                Match(
                    league_id=league_id,
                    round=round_number,
                    type=MatchType.LEAGUE,
                    home_club_id=home_id,
                    away_club_id=away_id,
                    home_lineup_id=lineup_by_club_id[home_id],
                    away_lineup_id=lineup_by_club_id[away_id],
                    status=MatchStatus.SCHEDULED,
                )
            )
        round_number = round_number + 1

    db.add_all(matches_to_create)
    league.status = LeagueStatus.IN_PROGRESS

    # To Do: llamar al orquestador de partidos.
    await db.commit()


# ------------------------------------------
def generate_fixture(club_ids: list[str]) -> list[list[tuple[str, str]]]:
    # devuelve una lista de rondas, cada ronda es una lista de partidos
    if len(club_ids) < 3:
        raise ConflictError("No hay suficientes clubes para generar un fixture")

    clubs: list[str | None] = list(club_ids)
    if len(clubs) % 2 == 1:
        clubs.append(None)

    total_clubs = len(clubs)
    number_of_rounds = total_clubs - 1

    rounds: list[list[tuple[str, str]]] = []

    for _round_number in range(number_of_rounds):
        round_matches = []

        # // 2 parte a la mitad la lista
        for i in range(total_clubs // 2):
            home = clubs[i]
            away = clubs[total_clubs - 1 - i]

            if (home is not None) and (away is not None):
                round_matches.append((home, away))

        rounds.append(round_matches)

        rotated: list[str | None] = [clubs[0], clubs[len(clubs) - 1], *clubs[1 : len(clubs) - 1]]
        clubs = rotated
    return rounds
