from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.exceptions import BadRequestError, NotFoundError
from futbot_server.models.club import Club
from futbot_server.models.competition import League, LeagueMembership
from futbot_server.models.enums import LeagueStatus
from futbot_server.schemas.league import (
    LeagueDetailResponse,
    LeagueItemResponse,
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
