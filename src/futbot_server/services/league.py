import asyncio
import random
from itertools import groupby
from typing import Any

from fastapi.logger import logger
from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.database import AsyncSessionLocal
from futbot_server.core.dependecies import (
    calculate_pagination,
    get_club_from_user,
    get_match_dt_behaviors,
    validate_lineup,
)
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from futbot_server.core.security import hash_password, verify_password
from futbot_server.models.club import Club, Lineup, LineupPlayer
from futbot_server.models.competition import League, LeagueMembership, Match
from futbot_server.models.enums import LeagueStatus, LineupRole, MatchStatus, MatchType
from futbot_server.models.player import Player
from futbot_server.models.user import User
from futbot_server.schemas.league import (
    CreateLeagueRequest,
    HistoryMatchItem,
    HistoryMatchPaginatedResponse,
    HistoryMatchResult,
    ItemRankingLeague,
    LeagueDetailResponse,
    LeagueItemResponse,
    LeagueResponse,
    RankingLeague,
    Round,
    TeamDetailResponse,
)
from futbot_server.schemas.lineup import LineupSchema, StarterPlayerSchema
from futbot_server.services.lineup import get_starting_position
from futbot_server.services.match import (
    active_matches,
    run_match_task,
)
from futbot_server.services.sandbox.livematch import MatchController
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator

active_league_tasks: dict[str, asyncio.Task[None]] = {}
ROUND_GAP_SECONDS = 120  # 2 minutos reales entre ronda y ronda


async def get_ranking_by_league(
    db: AsyncSession, league_id: str, current_user: User
) -> RankingLeague:
    league = await check_league_existance(db, league_id)

    result = await db.execute(
        select(LeagueMembership, Club)
        .join(Club, Club.id == LeagueMembership.club_id)
        .where(LeagueMembership.league_id == league.id)
    )
    rows = result.all()  # lista de tuplas (membership, club)

    if league.status == LeagueStatus.IN_PROGRESS or league.status == LeagueStatus.FINISHED:
        items = []
        for membership, club in rows:
            items.append(
                ItemRankingLeague(
                    position=0,  # se calcula luego
                    club_id=club.id,
                    name=club.name,
                    avatar_url=club.avatar_url,
                    points=membership.points,
                    wins=membership.wins,
                    draws=membership.draws,
                    losses=membership.losses,
                    goals_for=membership.goals_for,
                    goals_against=membership.goals_against,
                    is_user_club=current_user.club is not None and club.id == current_user.club.id,
                )
            )
    else:
        items = []
        for _membership, club in rows:
            items.append(
                ItemRankingLeague(
                    position=0,  # luego se da una posicion por dar
                    club_id=club.id,
                    name=club.name,
                    avatar_url=club.avatar_url,
                    points=0,
                    wins=0,
                    draws=0,
                    losses=0,
                    goals_for=0,
                    goals_against=0,
                    is_user_club=current_user.club is not None and club.id == current_user.club.id,
                )
            )

    ranking = sorted(items, key=_ranking_key)
    i = 1
    for item in ranking:
        item.position = i
        i += 1

    return RankingLeague(items=ranking)


# -------------------AUX----------------------
def _ranking_key(item: ItemRankingLeague) -> tuple[int, int, int, str]:
    # los - son para que termine ordenado de mayor a menor
    return (-item.points, -item.goals_for, item.goals_against, item.club_id)


# -----------------------------------------
async def get_lineup_by_league(
    db: AsyncSession, league_id: str, current_user: User
) -> LineupSchema:
    await check_league_existance(db, league_id)

    result = await db.execute(select(Club).where(Club.owner_id == current_user.id))
    club = result.scalar_one_or_none()

    if club is None:
        raise NotFoundError(message="Su club no existe")

    membership = await get_league_membership(db, league_id, club.id)

    if membership is None:
        raise NotFoundError(message="Su club no participa de esta liga")

    lineup = membership.lineup
    starters = []
    for lp in lineup.lineup_players:
        if lp.role == LineupRole.STARTER:
            schema = StarterPlayerSchema(id=str(lp.player.id), order=lp.order)
            starters.append(schema)

    substitute = []
    for lp in lineup.lineup_players:
        if lp.role == LineupRole.SUBSTITUTE:
            substitute.append(str(lp.player.id))

    lineup_s = LineupSchema(formation=lineup.positions, starters=starters, substitutes=substitute)

    return lineup_s


# -----------------------------------------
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

    if league.status == LeagueStatus.IN_PROGRESS:
        fixture_s = await get_fixture(db, league_id)
        matches_s = await get_last_matches(db, league_id)
    else:
        fixture_s = []
        matches_s = []

    detail = LeagueDetailResponse(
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
        decided_by_penalties=league.decided_by_penalties,
        fixture=fixture_s,
        matches=matches_s,
    )

    return detail


# -------------------- AUX ---------------------
async def get_fixture(db: AsyncSession, league_id: str) -> list[Round]:
    result = await db.execute(
        select(Match).where(Match.league_id == league_id).order_by(Match.round)
    )
    matches = result.scalars().all()

    fixture = []

    # recordar!! group es (clave, iterable_de_elementos), groupby siempre recibe un invocador
    for round_number, group in groupby(matches, key=lambda m: m.round):
        round_matches = list(group)

        # Enmascarar resultados si el partido no ha terminado
        for match in round_matches:
            if match.status in (MatchStatus.SCHEDULED, MatchStatus.IN_PROGRESS):
                match.home_score = None
                match.away_score = None

                match.home_penalty_score = None
                match.away_penalty_score = None

        round_obj = Round(
            number=round_number,
            matches=round_matches,
        )
        fixture.append(round_obj)
    return fixture


# -------------------- AUX ---------------------
def get_round(match: Match) -> int | None:
    return match.round


# -------------------- AUX ---------------------
async def get_last_matches(db: AsyncSession, league_id: str) -> list[Match]:
    result = await db.execute(
        select(Match).where(Match.league_id == league_id).order_by(desc(Match.created_at)).limit(10)
    )
    matches = result.scalars().all()

    return list(matches)


# -----------------------------------------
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
            decided_by_penalties=league.decided_by_penalties,
        )
        for league in paginated
    ]


# -----------------------------------------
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


# -----------------------------------------
async def join_league_service(
    db: AsyncSession,
    league_id: str,
    user: User,
    lineup: LineupSchema,
    password: str | None = None,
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
    await validate_lineup(db, lineup, club)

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


# Deuda tecnica: esto se usa varias veces y hay que usarlo
async def check_league_existance(
    db: AsyncSession, league_id: str, options: list[Any] | None = None
) -> League:
    league = await db.get(League, league_id, options=options)
    if league is None:
        raise NotFoundError(message="La liga no existe")
    return league


async def get_league_membership(
    db: AsyncSession,
    league_id: str,
    club_id: str,
) -> LeagueMembership:

    membership_query = await db.execute(
        select(LeagueMembership)
        .options(
            selectinload(LeagueMembership.lineup)
            .selectinload(Lineup.lineup_players)
            .selectinload(LineupPlayer.player)
        )
        .where(
            LeagueMembership.league_id == league_id,
            LeagueMembership.club_id == club_id,
        )
    )

    membership = membership_query.scalar_one_or_none()

    if membership is None:
        raise NotFoundError(message="El club no está participando en esta liga")

    return membership


async def get_club_league_lineup(
    db: AsyncSession,
    league_id: str,
    club_id: str,
) -> LineupSchema:

    membership = await get_league_membership(db, league_id, club_id)
    # Obtenemos la información base del lineup (para la formación)
    lineup = await db.get(Lineup, membership.lineup_id)
    if lineup is None:
        raise NotFoundError(message="No se encontró la alineación registrada")

    # Consultamos todos los jugadores asociados a este lineup ordenados por su posición
    players_query = await db.execute(
        select(LineupPlayer)
        .where(LineupPlayer.lineup_id == membership.lineup_id)
        .order_by(LineupPlayer.order.asc())
    )
    players = players_query.scalars().all()

    # Separamos en titulares y suplentes para reconstruir el esquema
    starters = []
    substitutes = []

    for player in players:
        if player.role == LineupRole.STARTER:
            starters.append(StarterPlayerSchema(id=player.player_id, order=player.order))
        elif player.role == LineupRole.SUBSTITUTE:
            substitutes.append(player.player_id)

    # Retornamos el objeto validado con el esquema original
    return LineupSchema(formation=lineup.positions, starters=starters, substitutes=substitutes)


async def create_league(
    db: AsyncSession,
    data: CreateLeagueRequest,
    current_user: User,
) -> LeagueResponse:
    club = await get_club_from_user(db, current_user)

    await check_league_name(db, data.name)

    await validate_lineup(db, data.lineup, club)

    # Hago copia del lineup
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
        decided_by_penalties=data.decided_by_penalties,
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
    league = await check_league_existance(db, league_id)

    if league is None:
        raise NotFoundError(message="La liga no existe")

    if current_user.club is None or league.host_club_id != current_user.club.id:
        raise ForbiddenError(message="No tienes permiso para iniciar la liga")

    await start_league_service(db, league_id)


# ------------------------------------------
async def start_league_service(db: AsyncSession, league_id: str) -> None:
    # para la solicitud del sistema, cuando se llena la liga (esta peticion "la hace el club")
    league = await check_league_existance(db, league_id)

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
    await db.commit()

    league_task_key = f"league:{league_id}"
    active_league_tasks[league_task_key] = asyncio.create_task(
        run_league_rounds(league_id, league.match_duration, league.decided_by_penalties)
    )


# ------------------------------------------
async def change_league_lineup_service(
    league_id: str,
    lineup: LineupSchema,
    db: AsyncSession,
    current_user: User,
) -> None:

    # Verifico que la liga exista y no haya terminado
    league = await check_league_existance(db, league_id)
    if league.status == LeagueStatus.FINISHED:
        raise ConflictError(message="La liga ya termino")

    # Busco el club del usuario y todos los inscriptos a la liga
    club = await get_club_from_user(db, current_user)
    get_clubs_ids = await db.execute(
        select(LeagueMembership.club_id).where(LeagueMembership.league_id == league.id)
    )

    enrolled_club_ids = get_clubs_ids.scalars().all()
    if club.id not in enrolled_club_ids:
        raise ConflictError(message="El club no está inscripto")

    # Verificamos que el lineup es correcto
    await validate_lineup(db, lineup, club)

    # Obtenemos el lineup viejo y verificamos que el nuevo tenga los mismos players
    old_lineup = await get_club_league_lineup(db, league_id, club.id)

    lineup_players = set(starter.id for starter in lineup.starters).union(lineup.substitutes)
    old_lineup_players = set(starter.id for starter in old_lineup.starters).union(
        old_lineup.substitutes
    )

    if old_lineup_players != lineup_players:
        raise ConflictError(message="Los jugadores no son los mismos entre alineaciones")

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

    # Modificamos el membership con el nuevo lineup
    membership = await get_league_membership(db, league_id=league_id, club_id=club.id)
    membership.lineup_id = new_lineup.id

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


# ------------------------------------------
def build_match_state(match: Match) -> tuple[dict[str, object], dict[str, str]]:
    players: dict[str, dict[str, object]] = {}
    substitutes: dict[str, dict[str, object]] = {}
    bot_scripts: dict[str, str] = {}

    # --- TITULARES HOME ---
    home_starters = [lp for lp in match.home_lineup.lineup_players if lp.role == LineupRole.STARTER]
    for lineupPlayer in home_starters:
        pid = str(lineupPlayer.player_id)
        players[pid] = {
            "team": "home",
            "position": get_starting_position("home", lineupPlayer.order),
            "cooldown": 0,
            "pacss": {
                "power": lineupPlayer.player.power,
                "agility": lineupPlayer.player.agility,
                "control": lineupPlayer.player.control,
                "speed": lineupPlayer.player.speed,
                "strength": lineupPlayer.player.strength,
            },
        }
        if lineupPlayer.player.behavior is not None:
            bot_scripts[pid] = lineupPlayer.player.behavior.code

    # --- SUPLENTES HOME ---
    home_subs = [lp for lp in match.home_lineup.lineup_players if lp.role == LineupRole.SUBSTITUTE]
    for lineupPlayer in home_subs:
        pid = str(lineupPlayer.player_id)
        substitutes[pid] = {
            "team": "home",
            "cooldown": 0,
            "pacss": {
                "power": lineupPlayer.player.power,
                "agility": lineupPlayer.player.agility,
                "control": lineupPlayer.player.control,
                "speed": lineupPlayer.player.speed,
                "strength": lineupPlayer.player.strength,
            },
            "behaviour_id": lineupPlayer.player.behavior.id
            if lineupPlayer.player.behavior
            else None,
            "script": lineupPlayer.player.behavior.code
            if lineupPlayer.player.behavior
            else "move(0, 0)",
        }

    # --- TITULARES AWAY ---
    away_starters = [lp for lp in match.away_lineup.lineup_players if lp.role == LineupRole.STARTER]
    for lineupPlayer in away_starters:
        pid = str(lineupPlayer.player_id)
        players[pid] = {
            "team": "away",
            "position": get_starting_position("away", lineupPlayer.order),
            "cooldown": 0,
            "pacss": {
                "power": lineupPlayer.player.power,
                "agility": lineupPlayer.player.agility,
                "control": lineupPlayer.player.control,
                "speed": lineupPlayer.player.speed,
                "strength": lineupPlayer.player.strength,
            },
        }
        if lineupPlayer.player.behavior is not None:
            bot_scripts[pid] = lineupPlayer.player.behavior.code

    # --- SUPLENTES AWAY ---
    away_subs = [lp for lp in match.away_lineup.lineup_players if lp.role == LineupRole.SUBSTITUTE]
    for lineupPlayer in away_subs:
        pid = str(lineupPlayer.player_id)
        substitutes[pid] = {
            "team": "away",
            "cooldown": 0,
            "pacss": {
                "power": lineupPlayer.player.power,
                "agility": lineupPlayer.player.agility,
                "control": lineupPlayer.player.control,
                "speed": lineupPlayer.player.speed,
                "strength": lineupPlayer.player.strength,
            },
            "behaviour_id": lineupPlayer.player.behavior.id
            if lineupPlayer.player.behavior
            else None,
            "script": lineupPlayer.player.behavior.code
            if lineupPlayer.player.behavior
            else "move(0, 0)",
        }

    state = {
        "match_time": 0.0,
        "score": {"home": 0, "away": 0},
        "ball": {"position": [500.0, 300.0], "velocity": [0.0, 0.0]},
        "goals": {"home": [0.0, 300.0], "away": [1000.0, 300.0]},
        "players": players,
        "substitutes": substitutes,  # <- NUEVA INYECCIÓN AL STATE
    }

    return state, bot_scripts


# ------------------------------------------
async def run_single_match(
    match_id: str, match_duration: int, decided_by_penalties: bool = False
) -> None:
    # abrimos una nueva sesion para que pueda correr aunque el request original haya terminado
    # usar la db: AsyncSession pasada por parametro no funciona porque
    # la sesion se cierra al terminar el request

    async with AsyncSessionLocal() as db:
        match = await db.get(
            Match,
            match_id,
            options=[
                selectinload(Match.home_club),
                selectinload(Match.away_club),
                selectinload(Match.home_lineup)
                .selectinload(Lineup.lineup_players)
                .selectinload(LineupPlayer.player)
                .selectinload(Player.behavior),
                selectinload(Match.away_lineup)
                .selectinload(Lineup.lineup_players)
                .selectinload(LineupPlayer.player)
                .selectinload(Player.behavior),
            ],
        )

        if match is None:
            logger.error("Match %s no encontrado al intentar arrancarlo", match_id)
            return
        state, bot_scripts = build_match_state(match)

        dt_codes = await get_match_dt_behaviors(db, match.home_club_id, match.away_club_id)

        orchestrator = MatchOrchestrator(
            state,
            bot_scripts,
            tps=30,
            duracion=match_duration,
            dt_scripts=dt_codes,
            penales=decided_by_penalties,
        )
        controller = MatchController(orchestrator)

        active_matches[match_id] = {"orchestrator": orchestrator, "controller": controller}

        match.status = MatchStatus.IN_PROGRESS
        await db.commit()

        await orchestrator.run()

        await run_match_task(match_id, db, orchestrator, controller)


# ------------------------------------------
async def get_ordered_round_numbers(db: AsyncSession, league_id: str) -> list[int]:
    result = await db.execute(
        select(Match.round)
        .where(Match.league_id == league_id)
        .distinct()
        .order_by(Match.round.asc())
    )
    rounds = result.scalars().all()
    return [round for round in rounds if round is not None]


# ------------------------------------------
async def load_round_match_ids(db: AsyncSession, league_id: str, round_number: int) -> list[str]:
    result = await db.execute(
        select(Match.id).where(
            Match.league_id == league_id,
            Match.round == round_number,
            Match.status == MatchStatus.SCHEDULED,
        )
    )

    id_matches = result.scalars().all()
    return list(id_matches)


# ------------------------------------------
async def run_league_rounds(
    league_id: str, match_duration: int, decided_by_penalties: bool = False
) -> None:
    async with AsyncSessionLocal() as db:
        round_numbers = await get_ordered_round_numbers(db, league_id)

    for round_number in round_numbers:
        async with AsyncSessionLocal() as db:
            match_ids = await load_round_match_ids(db, league_id, round_number)

            tasks = []
            for m_id in match_ids:
                # hasta que no se hace await, no se ejecuta la func.
                # Se crea toda la estructura lista para ser ejecutada. Esto es especial de async
                tasks.append(run_single_match(m_id, match_duration, decided_by_penalties))

            # gather recibe todas esas corrutinas y las ejecuta simultaneamente.
            # Si hay una excepcion en un elemento NO IMPIDE LA EJECUCION DEL RESTO
            await asyncio.gather(*tasks)

        is_last_round = round_number == len(round_numbers)
        if not is_last_round:
            await asyncio.sleep(ROUND_GAP_SECONDS)

    async with AsyncSessionLocal() as db:
        league = await db.get(League, league_id)
        if league is not None:
            league.status = LeagueStatus.FINISHED
            await db.commit()


# --------------------------------
# Endpoint: DELETE /leagues/{id}
# --------------------------------


async def delete_not_started_league_endpoint(db: AsyncSession, league_id: str, user: User) -> None:
    # VALIDACIONES
    # La liga existe
    league = await check_league_existance(
        db,
        league_id,
        options=[selectinload(League.memberships), selectinload(League.matches)],
    )

    # El usuario es dueño de la liga.
    if user.club is None or league.host_club_id != user.club.id:
        raise ForbiddenError("El usuario no es dueño de la liga")

    # La liga esta en PENDING
    if league.status != LeagueStatus.PENDING:
        raise ConflictError("La liga ya comenzó o finalizó")

    # ELIMINACION: junto para eliminar luego los lineups, luego lo demas con cascade
    memberships = league.memberships
    lineup_ids = set()
    for membership in memberships:
        lineup_ids.add(membership.lineup_id)

    await db.delete(league)
    await db.flush()

    if lineup_ids:
        await db.execute(delete(Lineup).where(Lineup.id.in_(lineup_ids)))

    await db.commit()


# -----------------------------------------
# Endpoint: GET /leagues/{id}/matches
# -----------------------------------------


async def get_league_matches_endpoint(
    db: AsyncSession,
    league_id: str,
    page: int | None,
    page_size: int | None,
) -> HistoryMatchPaginatedResponse:

    # Validar paginacion
    if page is not None and page < 1:
        raise BadRequestError("page debe ser mayor o igual a 1")
    if page_size is not None and page_size < 1:
        raise BadRequestError("pageSize debe ser mayor o igual a 1")

    # La liga existe
    await check_league_existance(db, league_id)

    # Primero pagino luego traigo los items, para no traer cosas de mas
    total_matches_from_league = (
        await db.execute(
            select(func.count()).select_from(Match).where(Match.league_id == league_id)
        )
    ).scalar_one()

    calc = calculate_pagination(page, page_size, total_matches_from_league)

    # Traigo los partidos con sus relaciones, solo los pedidos en la paginacion
    matches = (
        (
            await db.execute(
                select(Match)
                .options(selectinload(Match.home_club), selectinload(Match.away_club))
                .where(Match.league_id == league_id)
                .order_by(Match.round.desc(), Match.id.desc())
                .offset(calc.offset)
                .limit(calc.page_size)
            )
        )
        .scalars()
        .all()
    )

    # Armo los items:
    items = []

    for a_match in matches:
        is_finished = a_match.status == MatchStatus.FINISHED

        # los is not None son para mypy que se enoja
        if is_finished and a_match.home_score is not None and a_match.away_score is not None:
            result = HistoryMatchResult(
                home_score=a_match.home_score,
                away_score=a_match.away_score,
            )
        else:
            result = None

        # Se definio por pensales? <=> termino  y los penales son >0
        by_penalties = (
            is_finished
            and a_match.home_penalty_score is not None  # Para mypy
            and a_match.away_penalty_score is not None  # Para mypy
            and (a_match.home_penalty_score > 0 or a_match.away_penalty_score > 0)
        )

        home_club = TeamDetailResponse(
            club_id=a_match.home_club.id,
            name=a_match.home_club.name,
            avatar_url=a_match.home_club.avatar_url,
        )

        away_club = TeamDetailResponse(
            club_id=a_match.away_club.id,
            name=a_match.away_club.name,
            avatar_url=a_match.away_club.avatar_url,
        )

        items.append(
            HistoryMatchItem(
                match_id=a_match.id,
                round=a_match.round,
                by_penalties=by_penalties,
                home_club=home_club,
                away_club=away_club,
                status=a_match.status,
                result=result,
            )
        )

    return HistoryMatchPaginatedResponse(items=items, total_pages=calc.total_pages)


async def get_league_fixtures_service(
    db: AsyncSession, league_id: str, current_user: User
) -> list[Round]:

    # Verificar existencia (devuelve 404 si no existe)
    league = await db.get(League, league_id)
    if league is None:
        raise NotFoundError(message="La liga no existe")

    # Verificar estado (devuelve 409 si está en pending)
    if league.status == LeagueStatus.PENDING:
        raise ConflictError(message="La liga todavía no tiene partidos generados")

    fixture = await get_fixture(db, league_id)

    return fixture
