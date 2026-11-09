from fastapi import APIRouter, Depends, status

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
from futbot_server.schemas.league import (
    CreateLeagueRequest,
    HistoryMatchPaginatedResponse,
    JoinLeagueRequest,
    LeagueDetailResponse,
    LeagueItemResponse,
    LeagueResponse,
    RankingLeague,
    Round,
)
from futbot_server.schemas.lineup import LineupSchema
from futbot_server.services.league import (
    change_league_lineup_service,
    create_league,
    delete_not_started_league_endpoint,
    get_league_detail,
    get_league_fixtures_service,
    get_league_matches_endpoint,
    get_lineup_by_league,
    get_ranking_by_league,
    join_league_service,
    list_leagues,
    quit_league,
    start_league_as_host_service,
)

router = APIRouter(prefix="/leagues", tags=["Ligas"])

# Deuda tecnica: se usan status code HTTP


@router.get("/{id}/ranking", response_model=RankingLeague, status_code=status.HTTP_200_OK)
async def get_league_ranking(
    id: str,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> RankingLeague:

    return await get_ranking_by_league(db, id, current_user)


# ---------------------------------------
@router.get("/{id}/lineup", response_model=LineupSchema, status_code=200)
async def get_league_lineup(
    id: str,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> LineupSchema:

    return await get_lineup_by_league(db, id, current_user)


# ---------------------------------------
@router.get("", response_model=list[LeagueItemResponse], status_code=200)
async def list_leagues_endpoint(
    db: DbSessionDep,
    q: str | None = None,
    page: int | None = None,
    pageSize: int | None = None,
    current_user: User = Depends(get_current_user),
) -> list[LeagueItemResponse]:
    return await list_leagues(
        db=db,
        q=q,
        page=page,
        page_size=pageSize,
    )


@router.get("/{id}", response_model=LeagueDetailResponse, status_code=status.HTTP_200_OK)
async def get_league_detail_endpoint(
    id: str,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> LeagueDetailResponse:
    return await get_league_detail(
        db=db,
        league_id=id,
        current_user_id=current_user.id,
    )


@router.delete("/{id}/quitLeague", status_code=200)
async def quit_league_endpoint(
    id: str,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> None:
    return await quit_league(
        db=db,
        league_id=id,
        user_id=current_user.id,
    )


# ---------------------------------------------
@router.post("/", response_model=LeagueResponse, status_code=status.HTTP_201_CREATED)
async def create_league_endpoint(
    data: CreateLeagueRequest,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> LeagueResponse:
    new_league = await create_league(db, data, current_user)
    return new_league


@router.post("/{id}/join", status_code=status.HTTP_200_OK)
async def join_league_endpoint(
    id: str,
    data: JoinLeagueRequest,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> None:
    await join_league_service(db, id, current_user, data.lineup, data.password)


# --------------------------------------------
@router.post("/{league_id}/start", status_code=200)
async def start_league(
    league_id: str,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> None:
    await start_league_as_host_service(db, league_id, current_user)


# --------------------------------------------
@router.put("/{id}/lineup", status_code=status.HTTP_200_OK)
async def change_league_lineup_endpoint(
    id: str,
    db: DbSessionDep,
    data: LineupSchema,
    current_user: User = Depends(get_current_user),
) -> None:
    await change_league_lineup_service(db=db, league_id=id, lineup=data, current_user=current_user)


# ---------------------------------------------
@router.delete("/{id}", status_code=200)
async def delete_not_started_league(
    id: str, db: DbSessionDep, current_user: User = Depends(get_current_user)
) -> None:
    await delete_not_started_league_endpoint(db=db, league_id=id, user=current_user)


# ---------------------------------------
# Endpoint: GET /leagues/{id}/matches
# -----------------------------------------


@router.get("/{id}/matches", status_code=200, response_model=HistoryMatchPaginatedResponse)
async def get_league_matches(
    id: str,
    db: DbSessionDep,
    page: int | None = None,
    pageSize: int | None = None,
    current_user: User = Depends(get_current_user),
) -> HistoryMatchPaginatedResponse:
    return await get_league_matches_endpoint(db=db, league_id=id, page=page, page_size=pageSize)


# ----------------------------------------------
@router.get("/{id}/fixtures", response_model=list[Round], status_code=status.HTTP_200_OK)
async def get_league_fixtures_endpoint(
    id: str,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> list[Round]:
    return await get_league_fixtures_service(db, id, current_user)
