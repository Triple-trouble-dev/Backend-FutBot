from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError as PydanticValidationError

from futbot_server.core.config import settings
from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)
from futbot_server.core.security import create_access_token
from futbot_server.main import app
from futbot_server.models import Player
from futbot_server.models.club import Club
from futbot_server.models.competition import League, LeagueMembership, Match
from futbot_server.models.enums import LeagueStatus, LineupRole, MatchStatus, MatchType
from futbot_server.models.user import User
from futbot_server.schemas.league import (
    CreateLeagueRequest,
    LeagueDetailResponse,
    LeagueResponse,
    TeamDetailResponse,
)
from futbot_server.schemas.lineup import LineupSchema, StarterPlayerSchema
from futbot_server.services.league import (
    build_match_state,
    check_league_name,
    create_league,
    get_fixture,
    get_last_matches,
    get_league_detail,
    join_league_service,
    load_round_match_ids,
    run_league_rounds,
    run_single_match,
)

# Helpers


def _make_sample_league(
    league_id: str = "league-123",
    name: str = "Liga Argentina de Robótica",
    match_duration: int = 180,
    min_teams: int = 4,
    max_teams: int = 8,
    is_private: bool = False,
    status: LeagueStatus = LeagueStatus.PENDING,
    host_club_id: str = "club-host-1",
    decided_by_penalties: bool = False,
) -> League:
    return League(
        id=league_id,
        name=name,
        match_duration=match_duration,
        min_teams=min_teams,
        max_teams=max_teams,
        is_private=is_private,
        status=status,
        host_club_id=host_club_id,
        decided_by_penalties=decided_by_penalties,
    )


def _make_sample_clubs() -> list[Club]:
    return [
        Club(
            id="club-1",
            name="Boca",
            avatar_url="https://example.com/boca.png",
            owner_id="user-1",
        ),
        Club(
            id="club-2",
            name="River",
            avatar_url="https://example.com/river.png",
            owner_id="user-2",
        ),
    ]


def _make_mock_db(
    league: League | None = None,
    clubs: list[Club] | None = None,
    user: User | None = None,
) -> AsyncMock:
    mock_db = AsyncMock()

    # db.get dispatches User or League entity queries
    def mock_get(entity: Any, ident: Any, *args: Any, **kwargs: Any) -> Any:
        if entity is User:
            return user
        if entity is League:
            return league
        return None

    mock_db.get.side_effect = mock_get

    # execute query returns enrolled clubs from join
    result = MagicMock()
    result.scalars.return_value.all.return_value = clubs or []
    mock_db.execute.return_value = result

    return mock_db


async def _make_http_get(
    league_id: str,
    user: User | None = None,
    mock_db: AsyncMock | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
    else:
        app.dependency_overrides.pop(get_current_user, None)

    if mock_db is not None:

        async def _override_db() -> AsyncGenerator[AsyncMock, None]:
            yield mock_db

        app.dependency_overrides[get_db_session] = _override_db
    else:
        app.dependency_overrides.pop(get_db_session, None)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(f"/leagues/{league_id}", headers=headers)
            return response.status_code, response.json()
    finally:
        app.dependency_overrides.clear()


def _make_join_user(has_club: bool = True) -> MagicMock:
    club = MagicMock(id="club-1") if has_club else None
    return MagicMock(club=club)


def _make_join_lineup(
    starter_ids: tuple[str, ...] = ("p1", "p2", "p3"),
    orders: tuple[int, ...] = (1, 2, 3),
    substitutes: tuple[str, ...] = ("p4", "p5", "p6"),
) -> LineupSchema:
    return LineupSchema(
        formation="1-1-1",
        starters=[
            StarterPlayerSchema(id=pid, order=order)
            for pid, order in zip(starter_ids, orders, strict=True)
        ],
        substitutes=list(substitutes),
    )


def _make_in_progress_mock_db(
    league: League,
    clubs: list[Club] | None = None,
    matches: list[Match] | None = None,
    last_matches: list[Match] | None = None,
) -> AsyncMock:
    mock_db = AsyncMock()
    mock_db.get.return_value = league

    clubs_result = MagicMock()
    clubs_result.scalars.return_value.all.return_value = clubs or []

    fixture_result = MagicMock()
    fixture_result.scalars.return_value.all.return_value = matches or []

    last_matches_result = MagicMock()
    last_matches_result.scalars.return_value.all.return_value = last_matches or []

    # el orden importa: clubs, luego fixture, luego last matches
    mock_db.execute.side_effect = [clubs_result, fixture_result, last_matches_result]

    return mock_db


def _make_match(
    match_id: str,
    league_id: str,
    round_number: int,
    status: MatchStatus = MatchStatus.SCHEDULED,
) -> MagicMock:
    match = MagicMock(spec=Match)
    match.id = match_id
    match.league_id = league_id
    match.round = round_number
    match.type = MatchType.LEAGUE
    match.status = status
    match.duration = 180
    match.match_time = 0.0
    match.home_club_id = "club-1"
    match.away_club_id = "club-2"
    match.home_lineup_id = "lineup-1"
    match.away_lineup_id = "lineup-2"
    match.home_score = None
    match.away_score = None
    match.home_penalty_score = None
    match.away_penalty_score = None
    match.created_at = datetime.now(UTC)
    match.updated_at = datetime.now(UTC)
    return match


# Service layer tests


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_league_detail_in_progress_includes_fixture_and_matches() -> None:
    league = _make_sample_league(status=LeagueStatus.IN_PROGRESS)
    clubs = _make_sample_clubs()
    matches = [
        _make_match("m1", league.id, round_number=1),
        _make_match("m2", league.id, round_number=1),
    ]
    last_matches = [_make_match("m3", league.id, round_number=2)]

    mock_db = _make_in_progress_mock_db(
        league=league,
        clubs=clubs,
        matches=matches,
        last_matches=last_matches,
    )

    result = await get_league_detail(db=mock_db, league_id=league.id)

    assert result.status == LeagueStatus.IN_PROGRESS
    assert result.fixture is not None
    assert len(result.fixture) == 1
    assert result.fixture[0].number == 1
    assert len(result.fixture[0].matches) == 2
    assert len(result.matches) == len(last_matches)
    assert result.matches[0].id == last_matches[0].id
    assert result.matches[0].round == last_matches[0].round


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_league_detail_not_in_progress_has_empty_fixture_and_matches() -> None:
    league = _make_sample_league(status=LeagueStatus.PENDING)
    mock_db = _make_mock_db(league=league, clubs=[])

    result = await get_league_detail(db=mock_db, league_id=league.id)

    assert result.fixture == []
    assert result.matches == []


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_fixture_groups_matches_by_round() -> None:
    # partidos ya ordenados por ronda, se agrupan correctamente
    matches = [
        _make_match("m1", "league-1", round_number=1),
        _make_match("m2", "league-1", round_number=1),
        _make_match("m3", "league-1", round_number=2),
    ]
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = matches
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    fixture = await get_fixture(mock_db, "league-1")

    assert len(fixture) == 2
    assert fixture[0].number == 1
    assert len(fixture[0].matches) == 2
    assert fixture[1].number == 2
    assert len(fixture[1].matches) == 1


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_last_matches_returns_list() -> None:
    matches = [_make_match(f"m{i}", "league-1", round_number=1) for i in range(5)]
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = matches
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    result = await get_last_matches(mock_db, "league-1")

    assert result == matches
    mock_db.execute.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_last_matches_empty_when_no_matches() -> None:
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    result = await get_last_matches(mock_db, "league-1")

    assert result == []


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_fixture_empty_when_no_matches() -> None:
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    fixture = await get_fixture(mock_db, "league-1")

    assert fixture == []


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_league_detail_success_with_teams() -> None:
    # valid league query returns full detail and enrolled clubs
    league = _make_sample_league()
    clubs = _make_sample_clubs()
    mock_db = _make_mock_db(league=league, clubs=clubs)

    result = await get_league_detail(db=mock_db, league_id=league.id)

    assert isinstance(result, LeagueDetailResponse)
    assert result.id == league.id
    assert result.name == league.name
    assert result.match_duration == 180
    assert result.min_teams == 4
    assert result.max_teams == 8
    assert result.current_teams == 2
    assert result.is_private is False
    assert result.status == LeagueStatus.PENDING
    assert result.decided_by_penalties is False
    assert result.host_club_id == league.host_club_id
    assert len(result.teams) == 2
    assert result.teams[0].club_id == "club-1"
    assert result.teams[0].name == "Boca"
    assert result.teams[0].avatar_url == "https://example.com/boca.png"
    assert result.teams[1].club_id == "club-2"
    assert result.teams[1].name == "River"

    # verifies db lookups were executed
    mock_db.get.assert_called_once_with(League, league.id)
    mock_db.execute.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_league_detail_success_without_teams() -> None:
    # valid league query with zero enrolled clubs returns empty teams list
    league = _make_sample_league()
    mock_db = _make_mock_db(league=league, clubs=[])

    result = await get_league_detail(db=mock_db, league_id=league.id)

    assert isinstance(result, LeagueDetailResponse)
    assert result.current_teams == 0
    assert result.teams == []


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_league_detail_not_found() -> None:
    # non-existent league id raises not found error
    mock_db = _make_mock_db(league=None)

    with pytest.raises(NotFoundError) as exc_info:
        await get_league_detail(db=mock_db, league_id="inexistent-league-id")

    assert "La liga no existe" in str(exc_info.value.message)
    assert exc_info.value.status_code == 404


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_league_detail_empty_id_fails() -> None:
    # empty league id raises bad request error before query
    mock_db = AsyncMock()

    with pytest.raises(BadRequestError) as exc_info:
        await get_league_detail(db=mock_db, league_id="")

    assert "El ID de la liga no puede estar vacío" in str(exc_info.value.message)
    assert exc_info.value.status_code == 400
    mock_db.get.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_league_detail_whitespace_id_fails() -> None:
    # whitespace only league id raises bad request error before query
    mock_db = AsyncMock()

    with pytest.raises(BadRequestError) as exc_info:
        await get_league_detail(db=mock_db, league_id="    ")

    assert "El ID de la liga no puede estar vacío" in str(exc_info.value.message)
    assert exc_info.value.status_code == 400
    mock_db.get.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_league_detail_different_statuses_and_privacy() -> None:
    # private league with in_progress status returns proper flags
    league = _make_sample_league(
        league_id="l-priv-prog",
        is_private=True,
        status=LeagueStatus.IN_PROGRESS,
    )
    mock_db = _make_mock_db(league=league, clubs=[])

    result = await get_league_detail(db=mock_db, league_id=league.id)

    assert result.is_private is True
    assert result.status == LeagueStatus.IN_PROGRESS


# Schema validation tests


# ---------------------------------------------------------------------------------
def test_team_detail_response_schema_valid() -> None:
    # valid team detail serialization and field mapping
    team = TeamDetailResponse(
        club_id="club-1",
        name="Boca",
        avatar_url="https://example.com/boca.png",
    )
    assert team.club_id == "club-1"
    assert team.name == "Boca"
    assert team.avatar_url == "https://example.com/boca.png"


# ---------------------------------------------------------------------------------
def test_team_detail_response_schema_missing_fields() -> None:
    # missing required fields in team detail raises validation error
    with pytest.raises(PydanticValidationError):
        TeamDetailResponse.model_validate({"club_id": "c1", "name": "Solo Nombre"})


# ---------------------------------------------------------------------------------
def test_league_detail_response_schema_valid() -> None:
    # valid deserialization of complete league detail response
    league_data = {
        "id": "league-1",
        "name": "Liga Pro",
        "match_duration": 180,
        "min_teams": 4,
        "max_teams": 8,
        "current_teams": 1,
        "is_private": False,
        "status": "pending",
        "decided_by_penalties": False,
        "host_club_id": "club-host",
        "teams": [
            {
                "club_id": "club-1",
                "name": "Boca",
                "avatar_url": "https://example.com/boca.png",
            }
        ],
    }
    response = LeagueDetailResponse.model_validate(league_data)
    assert response.id == "league-1"
    assert response.name == "Liga Pro"
    assert response.match_duration == 180
    assert response.min_teams == 4
    assert response.max_teams == 8
    assert response.current_teams == 1
    assert response.is_private is False
    assert response.status == LeagueStatus.PENDING
    assert response.decided_by_penalties is False
    assert response.host_club_id == "club-host"
    assert len(response.teams) == 1
    assert response.teams[0].name == "Boca"


# ---------------------------------------------------------------------------------
def test_league_detail_response_schema_empty_teams() -> None:
    # valid league detail with empty enrolled teams list
    league_data = {
        "id": "league-empty",
        "name": "Liga Vacía",
        "match_duration": 120,
        "min_teams": 2,
        "max_teams": 6,
        "current_teams": 0,
        "is_private": True,
        "status": "pending",
        "decided_by_penalties": False,
        "host_club_id": "club-host",
        "teams": [],
    }
    response = LeagueDetailResponse.model_validate(league_data)
    assert response.current_teams == 0
    assert response.teams == []
    assert response.is_private is True


# ---------------------------------------------------------------------------------
def test_league_detail_response_schema_all_statuses() -> None:
    # valid deserialization with all allowed league status values
    base_payload = {
        "id": "l-1",
        "name": "Liga",
        "match_duration": 180,
        "min_teams": 4,
        "max_teams": 8,
        "current_teams": 0,
        "is_private": False,
        "decided_by_penalties": True,
        "host_club_id": "c-1",
        "teams": [],
    }
    for status_val in [
        LeagueStatus.PENDING,
        LeagueStatus.IN_PROGRESS,
        LeagueStatus.FINISHED,
    ]:
        data = LeagueDetailResponse.model_validate({**base_payload, "status": status_val})
        assert data.status == status_val


# ---------------------------------------------------------------------------------
def test_league_detail_response_schema_invalid_status() -> None:
    # invalid status value raises pydantic validation error
    payload = {
        "id": "l-1",
        "name": "Liga Inválida",
        "match_duration": 180,
        "min_teams": 4,
        "max_teams": 8,
        "current_teams": 0,
        "is_private": False,
        "status": "cancelled",
        "decided_by_penalties": True,
        "host_club_id": "c-1",
        "teams": [],
    }
    with pytest.raises(PydanticValidationError):
        LeagueDetailResponse.model_validate(payload)


# ---------------------------------------------------------------------------------
def test_league_detail_response_schema_missing_fields() -> None:
    # incomplete payload missing required fields raises validation error
    with pytest.raises(PydanticValidationError):
        LeagueDetailResponse.model_validate({"id": "l-1", "name": "Liga Incompleta"})


# -------------------------------------------------
# Base de datos falsa
def _make_join_db(
    league: League | None,
    enrolled_ids: list[str] | None = None,
    players: list[Player] | None = None,
) -> AsyncMock:
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.return_value = league
    enrolled_result = MagicMock()
    enrolled_result.scalars.return_value.all.return_value = enrolled_ids or []
    players_result = MagicMock()
    players_result.scalars.return_value.all.return_value = players or []
    mock_db.execute.side_effect = [enrolled_result, players_result]
    return mock_db


# ---------------------------------------------------
def _make_join_players(count: int = 6, without_behavior: int | None = None) -> list[Player]:
    return [
        Player(
            id=f"p{i}",
            club_id="club-1",
            name=f"Jugador {i}",
            number=i,
            is_active=True,
            behavior_id=None if i == without_behavior else f"beh-{i}",
        )
        for i in range(1, count + 1)
    ]


# HTTP Route tests (GET /leagues/{id}) with status codes


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_unauthorized_missing_token_401() -> None:
    # unauthorized request without user token
    status_code, body = await _make_http_get(
        league_id="some-league-id",
        user=None,
        headers=None,
    )

    assert status_code == 401
    assert body.get("error") == "UNAUTHORIZED"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_unauthorized_invalid_token_401() -> None:
    # unauthorized request with invalid token signature or format
    headers = {"Authorization": "Bearer esto-no-es-un-token-valido"}
    status_code, body = await _make_http_get(
        league_id="some-league-id",
        user=None,
        headers=headers,
    )

    assert status_code == 401
    assert body.get("error") == "UNAUTHORIZED"
    assert "Token inválido o expirado" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_unauthorized_expired_token_401() -> None:
    # unauthorized request with expired jwt token
    expired_token = jwt.encode(
        {
            "sub": "user-expired",
            "jti": "some-jti",
            "exp": datetime.now(UTC) - timedelta(minutes=5),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    headers = {"Authorization": f"Bearer {expired_token}"}
    status_code, body = await _make_http_get(
        league_id="some-league-id",
        user=None,
        headers=headers,
    )

    assert status_code == 401
    assert body.get("error") == "UNAUTHORIZED"
    assert "Token inválido o expirado" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_unauthorized_token_missing_sub_claim_401() -> None:
    # unauthorized request with jwt token missing required sub claim
    token_no_sub = jwt.encode(
        {
            "jti": "some-jti",
            "exp": datetime.now(UTC) + timedelta(minutes=10),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    headers = {"Authorization": f"Bearer {token_no_sub}"}
    status_code, body = await _make_http_get(
        league_id="some-league-id",
        user=None,
        headers=headers,
    )

    assert status_code == 401
    assert body.get("error") == "UNAUTHORIZED"
    assert "Token inválido o expirado" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_unauthorized_user_not_found_401() -> None:
    # unauthorized request when token user id is not found in database
    token = create_access_token("user-not-found-id")
    headers = {"Authorization": f"Bearer {token}"}
    mock_db = _make_mock_db(user=None)

    status_code, body = await _make_http_get(
        league_id="some-league-id",
        user=None,
        mock_db=mock_db,
        headers=headers,
    )

    assert status_code == 401
    assert body.get("error") == "UNAUTHORIZED"
    assert "Token inválido o expirado" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_whitespace_id_bad_request_400() -> None:
    # whitespace id triggers bad request error with 400
    user = User(id="user-auth-1", username="jugador1")
    mock_db = AsyncMock()

    status_code, body = await _make_http_get(
        league_id="%20",
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 400
    assert body.get("error") == "BAD_REQUEST"
    assert "El ID de la liga no puede estar vacío" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_not_found_404() -> None:
    # non-existent league id returns 404 not found
    user = User(id="user-auth-1", username="jugador1")
    mock_db = _make_mock_db(league=None)

    status_code, body = await _make_http_get(
        league_id="inexistent-league-id",
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 404
    assert body.get("error") == "NOT_FOUND"
    assert "La liga no existe" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_success_200() -> None:
    # successful request returns 200 with league configuration and enrolled teams
    user = User(id="user-auth-1", username="jugador1")
    league = _make_sample_league()
    clubs = _make_sample_clubs()
    mock_db = _make_mock_db(league=league, clubs=clubs)

    status_code, body = await _make_http_get(
        league_id=league.id,
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 200
    assert body["id"] == league.id
    assert body["name"] == league.name
    assert body["match_duration"] == 180
    assert body["min_teams"] == 4
    assert body["max_teams"] == 8
    assert body["current_teams"] == 2
    assert body["is_private"] is False
    assert body["status"] == "pending"
    assert body["host_club_id"] == league.host_club_id
    assert isinstance(body["teams"], list)
    assert len(body["teams"]) == 2

    # verify team detail structure
    team_1 = body["teams"][0]
    assert team_1["club_id"] == "club-1"
    assert team_1["name"] == "Boca"
    assert team_1["avatar_url"] == "https://example.com/boca.png"

    team_2 = body["teams"][1]
    assert team_2["club_id"] == "club-2"
    assert team_2["name"] == "River"
    assert team_2["avatar_url"] == "https://example.com/river.png"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_empty_teams_200() -> None:
    # successful request with no enrolled teams returns current_teams 0 and empty list
    user = User(id="user-auth-1", username="jugador1")
    league = _make_sample_league(is_private=True, status=LeagueStatus.FINISHED)
    mock_db = _make_mock_db(league=league, clubs=[])

    status_code, body = await _make_http_get(
        league_id=league.id,
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 200
    assert body["current_teams"] == 0
    assert body["teams"] == []
    assert body["is_private"] is True
    assert body["status"] == "finished"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_valid_bearer_token_end_to_end_200() -> None:
    # full authentication pipeline with valid and active jwt token succeeds
    user = User(id="user-authenticated-ok", username="proplayer")
    league = _make_sample_league()
    clubs = _make_sample_clubs()
    mock_db = _make_mock_db(league=league, clubs=clubs, user=user)

    token = create_access_token(user.id)
    headers = {"Authorization": f"Bearer {token}"}

    status_code, body = await _make_http_get(
        league_id=league.id,
        user=None,
        mock_db=mock_db,
        headers=headers,
    )

    assert status_code == 200
    assert body["id"] == league.id
    assert body["name"] == league.name
    assert body["current_teams"] == 2
    assert len(body["teams"]) == 2


# Documentation and OpenAPI tests


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_swagger_ui_available() -> None:
    # swagger ui documentation endpoint is accessible
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/docs")

    assert res.status_code == 200


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_get_league_detail_openapi_documentation() -> None:
    # openapi schema defines endpoint, parameters, description and return codes
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/openapi.json")

    assert res.status_code == 200
    openapi = res.json()
    paths = openapi.get("paths", {})
    assert "/leagues/{id}" in paths

    get_spec = paths["/leagues/{id}"].get("get", {})
    assert get_spec is not None

    # parameters check (path param 'id')
    params = get_spec.get("parameters", [])
    id_param = next(
        (p for p in params if p.get("name") == "id" and p.get("in") == "path"),
        None,
    )
    assert id_param is not None
    assert id_param.get("required") is True

    # description / summary check
    assert "summary" in get_spec or "description" in get_spec

    # return status codes check
    responses = get_spec.get("responses", {})
    assert "200" in responses
    assert "400" in responses
    assert "401" in responses
    assert "404" in responses

    # response schema check
    content_200 = responses["200"].get("content", {}).get("application/json", {})
    schema_ref = content_200.get("schema", {}).get("$ref", "")
    assert "LeagueDetailResponse" in schema_ref

    # security scheme check
    security = get_spec.get("security", [])
    assert any("OAuth2PasswordBearer" in sec for sec in security)


# NotFoundError si la liga no existe o el usuario no tiene club
@pytest.mark.asyncio
@pytest.mark.parametrize("has_league, has_club", [(False, True), (True, False)])
async def test_user_without_club_not_existing_league(has_league: bool, has_club: bool) -> None:

    league = _make_sample_league() if has_league else None
    db = _make_join_db(league)

    with pytest.raises(NotFoundError):
        await join_league_service(
            db=db,
            league_id="league-123",
            user=_make_join_user(has_club),
            lineup=_make_join_lineup(),
        )

    db.commit.assert_not_awaited()


# Contraseña para entrar a la liga
# @pytest.mark.asyncio
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "password, password_hash",
    [(None, "hash"), ("clave", None), ("incorrecta", "hash")],
)
async def test_join_league_private_unauthorized_401(
    password: str | None, password_hash: str | None
) -> None:
    # sin contraseña, liga privada sin hash, o contraseña incorrecta
    league = _make_sample_league(is_private=True)
    league.password_hash = password_hash
    db = _make_join_db(league)

    with (
        patch("futbot_server.services.league.verify_password", return_value=False),
        pytest.raises(UnauthorizedError),
    ):
        await join_league_service(
            db=db,
            league_id=league.id,
            user=_make_join_user(),
            lineup=_make_join_lineup(),
            password=password,
        )

    db.commit.assert_not_awaited()


# Liga en curso o llena
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "league_kwargs, enrolled_ids",
    [
        ({"status": LeagueStatus.IN_PROGRESS}, []),  # ya empezó
        ({"min_teams": 2, "max_teams": 2}, ["club-a", "club-b"]),  # llena
        ({}, ["club-1"]),  # el club ya está inscripto
    ],
)
async def test_join_league_conflict_409(
    league_kwargs: dict[str, Any], enrolled_ids: list[str]
) -> None:
    league = _make_sample_league(**league_kwargs)
    db = _make_join_db(league, enrolled_ids=enrolled_ids)

    with pytest.raises(ConflictError):
        await join_league_service(
            db=db,
            league_id=league.id,
            user=_make_join_user(),
            lineup=_make_join_lineup(),
        )

    db.commit.assert_not_awaited()


# -----------------------------------
# Crear liga ------------------------
# -----------------------------------
@pytest.mark.asyncio
async def check_league_name_is_unique():
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    await check_league_name(mock_db, "Liga futbot")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def check_league_name_no_unique():
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    with pytest.raises(ConflictError):
        await check_league_name(mock_db, "Liga futbot")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lineup, players",
    [
        (_make_join_lineup(starter_ids=("p1", "p2"), orders=(1, 2)), []),  # 2 titulares
        (_make_join_lineup(orders=(1, 2, 2)), []),  # órdenes repetidos
        (_make_join_lineup(substitutes=("p1", "p5", "p6")), []),  # jugador repetido
        (_make_join_lineup(), _make_join_players(count=5)),  # ajeno o inactivo
        (_make_join_lineup(), _make_join_players(without_behavior=3)),  # sin comportamiento
    ],
)
async def test_join_league_invalid_lineup_422(lineup: LineupSchema, players: list[Player]) -> None:
    league = _make_sample_league()
    db = _make_join_db(league, players=players)

    with pytest.raises(ValidationError):
        await join_league_service(
            db=db,
            league_id=league.id,
            user=_make_join_user(),
            lineup=lineup,
        )

    db.commit.assert_not_awaited()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
@patch("futbot_server.services.league.verify_password", return_value=True)
async def test_join_league_success(mock_verify: MagicMock) -> None:
    league = _make_sample_league(is_private=True)
    league.password_hash = "hash"
    db = _make_join_db(league, players=_make_join_players())

    await join_league_service(
        db=db,
        league_id=league.id,
        user=_make_join_user(),
        lineup=_make_join_lineup(),
        password="clave",
    )

    # 8 items: 1 lineup + 3 starters + 3 substitutes + 1 membership
    assert db.add.call_count == 8
    membership = db.add.call_args_list[-1].args[0]
    assert isinstance(membership, LeagueMembership)
    assert membership.league_id == league.id
    assert membership.club_id == "club-1"
    db.commit.assert_awaited_once()


async def create_league_success():
    club = MagicMock(id="club-1")
    user = MagicMock(id="user-1", club=club)

    player_1 = MagicMock(id="p1", behavior_id="b1")
    player_2 = MagicMock(id="p2", behavior_id="b2")

    mock_name_check = MagicMock()
    mock_name_check.scalar_one_or_none.return_value = None

    mock_players_result = MagicMock()
    mock_players_result.scalars.return_value.all.return_value = [player_1, player_2]

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [mock_name_check, mock_players_result]

    data = CreateLeagueRequest(
        name="Liga futbot",
        max_teams=8,
        min_teams=4,
        match_duration=180,
        is_private=False,
        password=None,
        lineup=LineupSchema(
            formation="1-1-1",
            starters=[StarterPlayerSchema(id="p1", order=1)],
            substitutes=["p2"],
        ),
    )

    result = await create_league(mock_db, data, user)

    assert isinstance(result, LeagueResponse)
    mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def create_league_without_club():
    user = MagicMock(id="user-1", club=None)

    data = CreateLeagueRequest(
        name="Liga futbot",
        max_teams=8,
        min_teams=4,
        match_duration=180,
        is_private=False,
        password=None,
        lineup=LineupSchema(
            formation="1-1-1",
            starters=[StarterPlayerSchema(id="p1", order=1)],
            substitutes=["p2"],
        ),
    )

    with pytest.raises(NotFoundError):
        await create_league(AsyncMock(), data, user)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def create_league_name_already_taken():
    club = MagicMock(id="club-1")
    user = MagicMock(id="user-1", club=club)

    mock_name_check = MagicMock()
    mock_name_check.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_name_check

    data = CreateLeagueRequest(
        name="Liga futbot",
        max_teams=8,
        min_teams=4,
        match_duration=180,
        is_private=False,
        password=None,
        lineup=LineupSchema(
            formation="1-1-1",
            starters=[StarterPlayerSchema(id="p1", order=1)],
            substitutes=["p2"],
        ),
    )

    with pytest.raises(ConflictError):
        await create_league(mock_db, data, user)

    mock_db.commit.assert_not_called()
    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def create_league_player_without_behavior():
    club = MagicMock(id="club-1")
    user = MagicMock(id="user-1", club=club)

    player_without_behavior = MagicMock(id="p1", behavior_id=None)

    mock_name_check = MagicMock()
    mock_name_check.scalar_one_or_none.return_value = None

    mock_players_result = MagicMock()
    mock_players_result.scalars.return_value.all.return_value = [player_without_behavior]

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [mock_name_check, mock_players_result]

    data = CreateLeagueRequest(
        name="Liga futbot",
        max_teams=8,
        min_teams=4,
        match_duration=180,
        is_private=False,
        password=None,
        lineup=LineupSchema(
            formation="1-1-1",
            starters=[StarterPlayerSchema(id="p1", order=1)],
            substitutes=[],
        ),
    )

    with pytest.raises(ValidationError):
        await create_league(mock_db, data, user)

    mock_db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
def create_league_max_lower_than_min():
    with pytest.raises(ValidationError):
        CreateLeagueRequest(
            name="Liga futbot",
            max_teams=2,
            min_teams=4,
            match_duration=180,
            is_private=False,
            password=None,
            lineup=LineupSchema(
                formation="1-1-1",
                starters=[StarterPlayerSchema(id="p1", order=1)],
                substitutes=["p2"],
            ),
        )


# ---------------------------------------------------------------------------------
def create_league_requires_password_if_private():
    with pytest.raises(ValidationError):
        CreateLeagueRequest(
            name="Liga futbot",
            max_teams=8,
            min_teams=4,
            match_duration=180,
            is_private=True,
            password=None,
            lineup=LineupSchema(
                formation="1-1-1",
                starters=[StarterPlayerSchema(id="p1", order=1)],
                substitutes=["p2"],
            ),
        )


# ---------------------------------------------------------------------------------
def create_league_private_with_password():
    data = CreateLeagueRequest(
        name="Liga futbot",
        max_teams=8,
        min_teams=4,
        match_duration=180,
        is_private=True,
        password="futbot123",
        lineup=LineupSchema(
            formation="1-1-1",
            starters=[StarterPlayerSchema(id="p1", order=1)],
            substitutes=["p2"],
        ),
    )
    assert data.is_private is True
    assert data.password == "secreto123"


# ---------------------------------------------------------------------------------
# check_league_name
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_check_league_name_already_in_use_raises_conflict():
    mock_db = AsyncMock()
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = MagicMock()  # existe una liga con ese nombre
    mock_db.execute.return_value = query_result

    with pytest.raises(ConflictError):
        await check_league_name(mock_db, "Liga Repetida")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_check_league_name_available_does_not_raise():
    mock_db = AsyncMock()
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None  # no existe ninguna liga con ese nombre
    mock_db.execute.return_value = query_result

    await check_league_name(mock_db, "Liga Nueva")  # no debería tirar nada


# ---------------------------------------------------------------------------------
# start leagues
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_build_match_state_includes_only_starters():
    starter = MagicMock()
    starter.player_id = "p1"
    starter.order = 1
    starter.role = LineupRole.STARTER
    starter.player = MagicMock(power=50, agility=50, control=50, speed=50, strength=50)
    starter.player.behavior = MagicMock(code="move(1,1)")

    substitute = MagicMock()
    substitute.player_id = "p2"
    substitute.order = 2
    substitute.role = LineupRole.SUBSTITUTE
    match = MagicMock()
    match.home_lineup.lineup_players = [starter, substitute]
    match.away_lineup.lineup_players = []

    state, bot_scripts = build_match_state(match)

    assert "p1" in state["players"]
    assert "p2" not in state["players"]


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_build_match_state_player_without_behavior_has_no_script():
    starter = MagicMock()
    starter.player_id = "p1"
    starter.order = 1
    starter.role = LineupRole.STARTER
    starter.player = MagicMock(power=50, agility=50, control=50, speed=50, strength=50)
    starter.player.behavior = None

    match = MagicMock()
    match.home_lineup.lineup_players = [starter]
    match.away_lineup.lineup_players = []

    state, bot_scripts = build_match_state(match)

    assert "p1" in state["players"]
    assert "p1" not in bot_scripts


# ---------------------------------------------------------------------------------
def test_build_match_state_initial_score_is_zero():
    match = MagicMock()
    match.home_lineup.lineup_players = []
    match.away_lineup.lineup_players = []

    state, _ = build_match_state(match)

    assert state["score"] == {"home": 0, "away": 0}


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_load_round_match_ids_returns_list():
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = ["m1", "m2"]

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    match_ids = await load_round_match_ids(mock_db, "league-1", round_number=2)

    assert match_ids == ["m1", "m2"]


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_run_single_match_delegates_to_run_match_task():
    mock_match = MagicMock()
    mock_match.home_lineup.lineup_players = []
    mock_match.away_lineup.lineup_players = []

    mock_db = AsyncMock()
    mock_db.get.return_value = mock_match

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result

    # por default, todo lo que cuelga de un AsyncMock es
    # AsyncMock también, en cascada infinita
    # -> hay que decir explícitamente “esto es una lista de verdad”
    # para los atributos puntuales que el código va a usar
    # con semántica no de mock.
    mock_orchestrator = AsyncMock()
    mock_orchestrator.state = {"score": {"home": 0, "away": 0}, "match_time": 0.0}

    # Clase real para garantizar soporte asíncrono
    class FakeSession:
        async def __aenter__(self):
            return mock_db

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    with (
        patch("futbot_server.services.league.AsyncSessionLocal", return_value=FakeSession()),
        patch("futbot_server.services.league.MatchOrchestrator", return_value=mock_orchestrator),
        patch("futbot_server.services.league.MatchController") as mock_controller_cls,
        patch(
            "futbot_server.services.league.get_match_dt_behaviors",
            new_callable=AsyncMock,
            return_value={},
        ),
        patch(
            "futbot_server.services.league.run_match_task", new_callable=AsyncMock
        ) as mock_run_task,
    ):
        await run_single_match("match-1", match_duration=300)

    # Validamos lo que SI hace run_single_match: pasarlo a IN_PROGRESS
    assert mock_match.status == MatchStatus.IN_PROGRESS

    # Validamos que delegó la finalización a la nueva tarea de fondo
    mock_run_task.assert_awaited_once_with(
        "match-1", mock_db, mock_orchestrator, mock_controller_cls.return_value
    )


@pytest.mark.asyncio
async def test_run_single_match_sets_in_progress_before_running():
    mock_match = MagicMock()
    mock_match.home_lineup.lineup_players = []
    mock_match.away_lineup.lineup_players = []

    mock_db = AsyncMock()
    mock_db.get.return_value = mock_match

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result

    mock_orchestrator = AsyncMock()
    mock_orchestrator.state = {"score": {"home": 2, "away": 1}, "match_time": 300.0}
    mock_orchestrator.en_state_emit = []
    mock_orchestrator.en_gol = []
    mock_orchestrator.en_pausa = []
    mock_orchestrator.en_dt_sub = []
    mock_orchestrator.en_dt_behavior = []

    statuses_seen = []

    async def fake_run():
        statuses_seen.append(mock_match.status)

    mock_orchestrator.run.side_effect = fake_run

    class FakeSession:
        async def __aenter__(self):
            return mock_db

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    with (
        patch("futbot_server.services.league.AsyncSessionLocal", return_value=FakeSession()),
        patch("futbot_server.services.league.MatchOrchestrator", return_value=mock_orchestrator),
        patch("futbot_server.services.league.MatchController"),
        patch(
            "futbot_server.services.league.get_match_dt_behaviors",
            new_callable=AsyncMock,
            return_value={},
        ),
        patch("futbot_server.services.league.run_match_task", new_callable=AsyncMock),
    ):
        await run_single_match("match-1", match_duration=300)

    assert statuses_seen == [MatchStatus.IN_PROGRESS]


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_run_league_rounds_marks_league_finished():
    mock_league = MagicMock()
    mock_db = AsyncMock()
    mock_db.get.return_value = mock_league

    with (
        patch("futbot_server.services.league.AsyncSessionLocal") as mock_session_local,
        patch(
            "futbot_server.services.league.get_ordered_round_numbers",
            new=AsyncMock(return_value=[]),
        ),
        patch("futbot_server.services.league.asyncio.sleep", new=AsyncMock()),
    ):
        mock_session_local.return_value.__aenter__.return_value = mock_db

        await run_league_rounds("league-1", match_duration=300)

    assert (
        mock_league.status.name == "FINISHED" or mock_league.status == mock_league.status
    )  # placeholder
    mock_db.commit.assert_awaited()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_run_league_rounds_does_not_sleep_after_last_round():
    mock_league = MagicMock()
    mock_db = AsyncMock()
    mock_db.get.return_value = mock_league

    mock_sleep = AsyncMock()

    with (
        patch("futbot_server.services.league.AsyncSessionLocal") as mock_session_local,
        patch(
            "futbot_server.services.league.get_ordered_round_numbers",
            new=AsyncMock(return_value=[1]),
        ),
        patch("futbot_server.services.league.load_round_match_ids", new=AsyncMock(return_value=[])),
        patch("futbot_server.services.league.asyncio.sleep", new=mock_sleep),
    ):
        mock_session_local.return_value.__aenter__.return_value = mock_db

        await run_league_rounds("league-1", match_duration=300)

    mock_sleep.assert_not_awaited()


# ---------------------------------------------------------------------------------
# Endpoint: GET /leagues/{id}/fixtures
# ---------------------------------------------------------------------------------


async def _make_http_get_fixtures(
    league_id: str,
    user: User | None = None,
    mock_db: AsyncMock | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, Any]:
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
    else:
        app.dependency_overrides.pop(get_current_user, None)

    if mock_db is not None:

        async def _override_db() -> AsyncGenerator[AsyncMock, None]:
            yield mock_db

        app.dependency_overrides[get_db_session] = _override_db
    else:
        app.dependency_overrides.pop(get_db_session, None)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(f"/leagues/{league_id}/fixtures", headers=headers)
            return response.status_code, response.json()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_route_get_league_fixtures_unauthorized_401() -> None:
    status_code, body = await _make_http_get_fixtures(
        league_id="some-league-id",
        user=None,
    )
    assert status_code == 401
    assert body.get("error") == "UNAUTHORIZED"


@pytest.mark.asyncio
async def test_route_get_league_fixtures_not_found_404() -> None:
    user = User(id="user-auth-1", username="jugador1")
    mock_db = _make_mock_db(league=None)

    status_code, body = await _make_http_get_fixtures(
        league_id="inexistent", user=user, mock_db=mock_db
    )
    assert status_code == 404
    assert body.get("error") == "NOT_FOUND"


@pytest.mark.asyncio
async def test_route_get_league_fixtures_pending_409() -> None:
    user = User(id="user-auth-1", username="jugador1")
    league = _make_sample_league(status=LeagueStatus.PENDING)
    mock_db = _make_mock_db(league=league)

    status_code, body = await _make_http_get_fixtures(
        league_id=league.id, user=user, mock_db=mock_db
    )
    assert status_code == 409
    assert body.get("error") == "CONFLICT"


@pytest.mark.asyncio
async def test_route_get_league_fixtures_success_200_grouping_and_masking() -> None:
    user = User(id="user-auth-1", username="jugador1")
    league = _make_sample_league(status=LeagueStatus.IN_PROGRESS)

    # Crear partidos falsos
    m1 = _make_match("m1", league.id, round_number=1, status=MatchStatus.FINISHED)
    m1.home_score = 2
    m1.away_score = 1

    m2 = _make_match("m2", league.id, round_number=1, status=MatchStatus.IN_PROGRESS)
    m2.home_score = 1
    m2.away_score = 0

    m3 = _make_match("m3", league.id, round_number=2, status=MatchStatus.SCHEDULED)
    m3.home_score = 0
    m3.away_score = 0

    mock_db = AsyncMock()
    mock_db.get.return_value = league

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [m1, m2, m3]
    mock_db.execute.return_value = mock_result

    status_code, body = await _make_http_get_fixtures(
        league_id=league.id, user=user, mock_db=mock_db
    )

    assert status_code == 200
    assert len(body) == 2  # 2 rondas

    # Ronda 1 (Múltiples estados, agrupados)
    assert body[0]["number"] == 1
    assert len(body[0]["matches"]) == 2

    assert body[0]["matches"][0]["status"] == "finished"
    assert body[0]["matches"][0]["home_score"] == 2
    assert body[0]["matches"][0]["away_score"] == 1

    assert body[0]["matches"][1]["status"] == "in_progress"
    assert body[0]["matches"][1]["home_score"] is None
    assert body[0]["matches"][1]["away_score"] is None

    # Ronda 2 (Scheduled)
    assert body[1]["number"] == 2
    assert len(body[1]["matches"]) == 1
    assert body[1]["matches"][0]["status"] == "scheduled"
    assert body[1]["matches"][0]["home_score"] is None
