from typing import BinaryIO

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.dependecies import (
    calculate_pagination,
    check_unique_number_player,
    get_club_for_owner,
    get_lineup_players,
)
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from futbot_server.core.storage import upload_avatar
from futbot_server.models.club import Club, Lineup
from futbot_server.models.competition import ClubStatistics, League, LeagueMembership, Match
from futbot_server.models.enums import LeagueStatus, LineupRole, MatchStatus
from futbot_server.models.player import Player
from futbot_server.models.user import User
from futbot_server.schemas.club import (
    ClubCreate,
    GetClubResponse,
    GetMatchHistoryItemResponse,
    ItemLeague,
    ItemMatch,
    MatchResult,
    OpponentClub,
    PaginatedMatchHistoryResponse,
    PlayerCreateRequest,
)
from futbot_server.schemas.lineup import LineupSchema, StarterPlayerSchema
from futbot_server.schemas.match import AwayHelper, HomeHelper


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

    # Creo ClubStatistics para el club
    club.statistics = ClubStatistics()

    db.add(club)

    await db.commit()
    await db.rollback()
    await db.refresh(club)
    return club


async def get_lineup(db: AsyncSession, club_id: str, current_user: User) -> LineupSchema:
    club = await get_club_for_owner(db, club_id, current_user)
    lineup = await db.get(Lineup, club.lineup_id)

    # NO DEBERIA PASAR pero mypy se enoja
    if lineup is None:
        raise NotFoundError("Lineup no encontrado")
    formation_l = lineup.positions

    list_substitutes = await get_lineup_players(db, club, LineupRole.SUBSTITUTE)
    list_starters = await get_lineup_players(db, club, LineupRole.STARTER)

    starters_l = [
        StarterPlayerSchema(id=player.player_id, order=player.order) for player in list_starters
    ]
    substitutes_l = []

    for lineup_player in list_substitutes:
        substitutes_l.append(lineup_player.player_id)
    return LineupSchema(formation=formation_l, starters=starters_l, substitutes=substitutes_l)


# Deuda tecnica: en muchos endpoints traemos todo desde la base
# y luego aplicamos paginacion.
# Es mas eficiente contar los items, calcular paginacion, y luego
# traer desde la base solo lo necesario, usando .offset y .limit
# como se hace en este endpoint


async def get_match_history_from_club_endpoint(
    db: AsyncSession,
    id: str,
    status: MatchStatus | None,
    page: int | None,
    page_size: int | None,
    current_user: User,
) -> PaginatedMatchHistoryResponse:
    # Validar paginacion
    if page is not None and page < 1:
        raise BadRequestError(message="page debe ser mayor o igual a 1")
    if page_size is not None and page_size < 1:
        raise BadRequestError(message="pageSize debe ser mayor o igual a 1")

    # Ver que el club exista
    club = await db.get(Club, id)
    if club is None:
        raise NotFoundError("El club no existe")

    # Filtros: partidos donde el club es local o visitante y status si viene
    filters = [or_(Match.home_club_id == id, Match.away_club_id == id)]
    if status is not None:
        filters.append(Match.status == status)

    # Contar cantidad de partidos para paginar
    total_matchs = (
        await db.execute(select(func.count()).select_from(Match).where(*filters))
    ).scalar_one()

    # Calcular paginacion
    page_calc = calculate_pagination(page, page_size, total_matchs)

    # Traer los partidos (ordeno por created_at y por id, aplico offset y limit)
    paginated_matchs = (
        (
            await db.execute(
                select(Match)
                .where(*filters)
                .order_by(Match.created_at.desc(), Match.id.desc())
                .offset(page_calc.offset)
                .limit(page_calc.page_size)
            )
        )
        .scalars()
        .all()
    )

    # Me traigo los clubs rivales en un diccionario
    clubs_id = set()  # Set con los id de los clubes rivales
    for a_match in paginated_matchs:
        if a_match.home_club_id != id:
            clubs_id.add(a_match.home_club_id)
        else:
            clubs_id.add(a_match.away_club_id)

    clubs = (await db.execute(select(Club).where(Club.id.in_(clubs_id)))).scalars().all()

    clubs_by_id = {}
    for a_club in clubs:
        clubs_by_id[a_club.id] = a_club

    clubs_by_match_id = {}
    for a_match in paginated_matchs:
        if a_match.home_club_id != id:
            opponent_club_id = a_match.home_club_id
        else:
            opponent_club_id = a_match.away_club_id

        club_rival = clubs_by_id[opponent_club_id]
        clubs_by_match_id[a_match.id] = OpponentClub(
            id=opponent_club_id, name=club_rival.name, avatar_url=club_rival.avatar_url
        )

    # Traer las ligas (si es que hay)
    leagues_id = set()
    for a_match in paginated_matchs:
        if a_match.league_id is not None:
            leagues_id.add(a_match.league_id)

    leagues = (await db.execute(select(League).where(League.id.in_(leagues_id)))).scalars().all()

    leagues_by_id = {}
    for a_league in leagues:
        leagues_by_id[a_league.id] = a_league

    # Armar item de respuesta
    items_response = []
    for a_match in paginated_matchs:
        if a_match.league_id is not None:
            league_name = leagues_by_id[a_match.league_id].name
        else:
            league_name = None

        if (
            a_match.status != MatchStatus.FINISHED
            or a_match.home_score is None  # si no pongo este y el de abajo mypy se enoja
            or a_match.away_score is None
        ):
            match_result = None
        elif a_match.home_club_id == id:
            match_result = MatchResult(
                club_score=a_match.home_score, opponent_score=a_match.away_score
            )
        else:
            match_result = MatchResult(
                club_score=a_match.away_score, opponent_score=a_match.home_score
            )

        items_response.append(
            GetMatchHistoryItemResponse(
                match_id=a_match.id,
                league_id=a_match.league_id,
                league_name=league_name,
                type=a_match.type,
                status=a_match.status,
                opponent_club=clubs_by_match_id[a_match.id],
                match_result=match_result,
            )
        )

    return PaginatedMatchHistoryResponse(items=items_response, total_pages=page_calc.total_pages)


# ------------------------------------------------------------
async def get_club_service(db: AsyncSession, club_id: str, current_user: User) -> GetClubResponse:
    club = await db.get(Club, club_id)
    if club is None:
        raise NotFoundError(message="Club no encontrado")

    stats = (
        await db.execute(select(ClubStatistics).where(ClubStatistics.club_id == club_id))
    ).scalar_one_or_none()

    if stats is None:
        matches_played = 0
        wins = 0
        draws = 0
        losses = 0
        goals_scored = 0
        goals_conceded = 0

    else:
        matches_played = stats.matches_played
        wins = stats.wins
        losses = stats.losses
        draws = stats.draws
        goals_scored = stats.goals_for
        goals_conceded = stats.goals_against

    win_rate = (wins / matches_played) if matches_played > 0 else 0.0
    user_club_id = current_user.club.id if current_user.club else None

    club_return = GetClubResponse(
        id=club.id,
        name=club.name,
        avatar_url=club.avatar_url,
        primary_color=club.primary_color,
        secondary_color=club.secondary_color,
        matches_played=matches_played,
        wins=wins,
        draws=draws,
        losses=losses,
        goals_scored=goals_scored,
        goals_conceded=goals_conceded,
        win_rate=round(win_rate, 2),
        my_club=(user_club_id == club_id),
        ranking_position=await get_position_ranking(db, club_id),
        leagues=await get_item_leagues_for_club(db, club.id),
        matches=await get_ten_matches(db, club_id),
    )

    return club_return


# ---------------------- Auxiliares --------------------------------------
async def get_item_leagues_for_club(db: AsyncSession, club_id: str) -> list[ItemLeague]:
    result = await db.execute(
        select(League)
        .join(LeagueMembership, LeagueMembership.league_id == League.id)
        .where(LeagueMembership.club_id == club_id)
        .where(~League.is_private)
        .where(League.status.in_([LeagueStatus.IN_PROGRESS, LeagueStatus.FINISHED]))
        .order_by(LeagueMembership.created_at.desc())
        .limit(10)
    )
    leagues = result.scalars().all()

    items_league = []
    for league in leagues:
        item = ItemLeague(id=league.id, name=league.name, status=league.status)
        items_league.append(item)

    return items_league


# -----------------------
async def get_ten_matches(db: AsyncSession, club_id: str) -> list[ItemMatch]:
    result_p = await db.execute(
        select(Match)
        .options(selectinload(Match.home_club), selectinload(Match.away_club))
        .join(League, League.id == Match.league_id)
        .where(~League.is_private)
        .where(or_(Match.home_club_id == club_id, Match.away_club_id == club_id))
        .where(Match.status == MatchStatus.IN_PROGRESS)
        .order_by(Match.created_at.desc())
        .limit(10)
    )
    matches_in_p = list(result_p.scalars().all())
    in_progress = len(matches_in_p)

    matches_finished = []
    if in_progress < 10:
        result_f = await db.execute(
            select(Match)
            .options(selectinload(Match.home_club), selectinload(Match.away_club))
            .join(League, League.id == Match.league_id)
            .where(~League.is_private)
            .where(or_(Match.home_club_id == club_id, Match.away_club_id == club_id))
            .where(Match.status == MatchStatus.FINISHED)
            .order_by(Match.created_at.desc())
            .limit(10 - in_progress)
        )
        matches_finished = list(result_f.scalars().all())

    matches = list(matches_in_p) + list(matches_finished)

    items_match = []
    for match in matches:
        item = ItemMatch(
            id=match.id,
            status=match.status,
            home=HomeHelper(
                id=match.home_club_id,
                name=match.home_club.name,
                avatar_url=match.home_club.avatar_url,
                primary_color=match.home_club.primary_color,
                secondary_color=match.home_club.secondary_color,
                score=match.home_score,
            ),
            away=AwayHelper(
                id=match.away_club_id,
                name=match.away_club.name,
                avatar_url=match.away_club.avatar_url,
                primary_color=match.away_club.primary_color,
                secondary_color=match.away_club.secondary_color,
                score=match.away_score,
            ),
        )
        items_match.append(item)

    return items_match


# -----------------------
def _ranking_key(stats: ClubStatistics) -> tuple[int, int, int, str]:
    # los - son para que termine ordenado de mayor a menor
    return (-stats.points, -stats.goals_for, stats.goals_against, stats.club_id)


async def get_position_ranking(db: AsyncSession, club_id: str) -> int | None:
    result = await db.execute(select(ClubStatistics).where(ClubStatistics.matches_played > 0))
    all_stats = result.scalars().all()

    ranked = sorted(all_stats, key=_ranking_key)

    for position, stats in enumerate(ranked, start=1):
        if stats.club_id == club_id:
            return position

    return None  # sin posicion en el ranking
