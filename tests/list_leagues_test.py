from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError as PydanticValidationError

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import BadRequestError
from futbot_server.main import app
from futbot_server.models.competition import League, LeagueMembership
from futbot_server.models.enums import LeagueStatus
from futbot_server.models.user import User
from futbot_server.schemas.league import LeagueItemResponse
from futbot_server.services.league import list_leagues

# Helpers


def _make_sample_league(
    league_id: str = "league-1",
    name: str = "Liga 1",
    match_duration: int = 180,
    min_teams: int = 4,
    max_teams: int = 8,
    is_private: bool = False,
    status: LeagueStatus = LeagueStatus.PENDING,
    host_club_id: str = "club-host-1",
    memberships: list[LeagueMembership] | None = None,
) -> League:
    league = League(
        id=league_id,
        name=name,
        match_duration=match_duration,
        min_teams=min_teams,
        max_teams=max_teams,
        is_private=is_private,
        status=status,
        host_club_id=host_club_id,
    )
    if memberships is not None:
        league.memberships = memberships
    return league


def _make_mock_db(leagues: list[League] | None = None) -> AsyncMock:
    mock_db = AsyncMock()

    result = MagicMock()
    result.scalars.return_value.all.return_value = leagues or []
    mock_db.execute.return_value = result

    return mock_db


async def _make_http_get(
    params: dict[str, Any] | None = None,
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
            response = await client.get("/leagues", params=params, headers=headers)
            try:
                body = response.json()
            except Exception:
                body = response.text
            return response.status_code, body
    finally:
        app.dependency_overrides.clear()


# Schema validation tests


# ---------------------------------------------------------------------------------
def test_league_item_response_schema_valid() -> None:
    # valid schema serialization with required fields
    data = LeagueItemResponse(
        id="league-10",
        name="Liga 1",
        min_teams=4,
        max_teams=8,
        current_teams=3,
        match_duration=180,
        is_private=False,
        status=LeagueStatus.PENDING,
    )

    assert data.id == "league-10"
    assert data.name == "Liga 1"
    assert data.current_teams == 3
    assert data.status == LeagueStatus.PENDING


# ---------------------------------------------------------------------------------
def test_league_item_response_schema_from_dict() -> None:
    # valid deserialization from dictionary payload
    payload = {
        "id": "league-11",
        "name": "Liga 2",
        "min_teams": 2,
        "max_teams": 6,
        "current_teams": 2,
        "match_duration": 120,
        "is_private": True,
        "status": "in_progress",
    }
    data = LeagueItemResponse.model_validate(payload)

    assert data.id == "league-11"
    assert data.is_private is True
    assert data.status == LeagueStatus.IN_PROGRESS


# ---------------------------------------------------------------------------------
def test_league_item_response_schema_invalid_status() -> None:
    # invalid status value raises pydantic validation error
    payload = {
        "id": "league-12",
        "name": "Liga 3",
        "min_teams": 4,
        "max_teams": 8,
        "current_teams": 0,
        "match_duration": 180,
        "is_private": False,
        "status": "cancelled",
    }
    with pytest.raises(PydanticValidationError):
        LeagueItemResponse.model_validate(payload)


# ---------------------------------------------------------------------------------
def test_league_item_response_schema_missing_fields() -> None:
    # missing required fields raises validation error
    payload = {"id": "league-13", "name": "Liga 4"}
    with pytest.raises(PydanticValidationError):
        LeagueItemResponse.model_validate(payload)


# Service layer tests (list_leagues)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_leagues_success_all_pending_and_in_progress() -> None:
    # returns pending and in progress leagues
    l1 = _make_sample_league(league_id="l-1", name="Liga 1", status=LeagueStatus.PENDING)
    l2 = _make_sample_league(league_id="l-2", name="Liga 2", status=LeagueStatus.IN_PROGRESS)
    mock_db = _make_mock_db([l1, l2])

    result = await list_leagues(db=mock_db)

    assert len(result) == 2
    assert result[0].id == "l-1"
    assert result[1].id == "l-2"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_leagues_filters_by_name_q() -> None:
    # filters leagues matching substring in query q
    l1 = _make_sample_league(league_id="l-1", name="Liga 1")
    l2 = _make_sample_league(league_id="l-2", name="Liga 2")
    mock_db = _make_mock_db([l1, l2])

    result = await list_leagues(db=mock_db, q="1")

    assert len(result) == 1
    assert result[0].name == "Liga 1"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_leagues_filters_by_name_case_insensitive() -> None:
    # filtering by name is case insensitive
    l1 = _make_sample_league(league_id="l-1", name="LIGA 1")
    l2 = _make_sample_league(league_id="l-2", name="Liga 2")
    mock_db = _make_mock_db([l1, l2])

    result = await list_leagues(db=mock_db, q="liga 1")

    assert len(result) == 1
    assert result[0].id == "l-1"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_leagues_excludes_finished_leagues() -> None:
    # SQL query filters out finished leagues by checking status IN (PENDING, IN_PROGRESS)
    mock_db = _make_mock_db([])

    await list_leagues(db=mock_db)

    mock_db.execute.assert_awaited_once()
    executed_query = mock_db.execute.call_args[0][0]
    sql_str = str(executed_query)
    assert "WHERE leagues.status IN" in sql_str
    assert LeagueStatus.PENDING in executed_query.whereclause.right.value
    assert LeagueStatus.IN_PROGRESS in executed_query.whereclause.right.value
    assert LeagueStatus.FINISHED not in executed_query.whereclause.right.value


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_leagues_without_page_returns_all() -> None:
    # without page query returns all available leagues
    leagues = [_make_sample_league(league_id=f"l-{i}", name=f"Liga {i}") for i in range(15)]
    mock_db = _make_mock_db(leagues)

    result = await list_leagues(db=mock_db, page=None, page_size=5)

    assert len(result) == 15


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_leagues_with_pagination() -> None:
    # paginates correctly with page and pageSize
    leagues = [_make_sample_league(league_id=f"l-{i}", name=f"Liga {i}") for i in range(15)]
    mock_db = _make_mock_db(leagues)

    page_1 = await list_leagues(db=mock_db, page=1, page_size=5)
    page_2 = await list_leagues(db=mock_db, page=2, page_size=5)

    assert len(page_1) == 5
    assert [item.id for item in page_1] == [f"l-{i}" for i in range(5)]
    assert len(page_2) == 5
    assert [item.id for item in page_2] == [f"l-{i}" for i in range(5, 10)]


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_leagues_calculates_current_teams_from_memberships() -> None:
    # current_teams count accurately reflects memberships
    m1 = LeagueMembership(id="m-1", league_id="l-1", club_id="c-1")
    m2 = LeagueMembership(id="m-2", league_id="l-1", club_id="c-2")
    league = _make_sample_league(league_id="l-1", memberships=[m1, m2])
    mock_db = _make_mock_db([league])

    result = await list_leagues(db=mock_db)

    assert len(result) == 1
    assert result[0].current_teams == 2


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_leagues_empty_result() -> None:
    # returns empty list when no leagues match query
    mock_db = _make_mock_db([])

    result = await list_leagues(db=mock_db, q="inexistente")

    assert result == []


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_leagues_invalid_page_raises_bad_request() -> None:
    # page less than 1 raises bad request error
    mock_db = _make_mock_db([])

    with pytest.raises(BadRequestError) as exc_info:
        await list_leagues(db=mock_db, page=0)

    assert exc_info.value.status_code == 400


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_leagues_invalid_page_size_raises_bad_request() -> None:
    # pageSize less than 1 raises bad request error
    mock_db = _make_mock_db([])

    with pytest.raises(BadRequestError) as exc_info:
        await list_leagues(db=mock_db, page_size=0)

    assert exc_info.value.status_code == 400


# HTTP Route tests (GET /leagues) with status codes


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_list_leagues_unauthorized_missing_token_401() -> None:
    # request without token returns 401
    status_code, body = await _make_http_get()

    assert status_code == 401
    assert body["error"] == "UNAUTHORIZED"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_list_leagues_unauthorized_invalid_token_401() -> None:
    # request with invalid token returns 401
    headers = {"Authorization": "Bearer token_invalido"}
    status_code, body = await _make_http_get(headers=headers)

    assert status_code == 401
    assert body["error"] == "UNAUTHORIZED"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_list_leagues_success_200() -> None:
    # authenticated request returns 200 ok and list of leagues
    user = User(id="user-1", username="test_user")
    l1 = _make_sample_league(league_id="l-1", name="Liga 1", status=LeagueStatus.PENDING)
    l2 = _make_sample_league(league_id="l-2", name="Liga 2", status=LeagueStatus.IN_PROGRESS)
    mock_db = _make_mock_db([l1, l2])

    status_code, body = await _make_http_get(user=user, mock_db=mock_db)

    assert status_code == 200
    assert isinstance(body, list)
    assert len(body) == 2
    assert body[0]["id"] == "l-1"
    assert body[0]["name"] == "Liga 1"
    assert body[1]["id"] == "l-2"
    assert body[1]["name"] == "Liga 2"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_list_leagues_filter_q_200() -> None:
    # query param q filters returned leagues in endpoint
    user = User(id="user-1", username="test_user")
    l1 = _make_sample_league(league_id="l-1", name="Liga 1")
    l2 = _make_sample_league(league_id="l-2", name="Liga 2")
    mock_db = _make_mock_db([l1, l2])

    status_code, body = await _make_http_get(params={"q": "1"}, user=user, mock_db=mock_db)

    assert status_code == 200
    assert len(body) == 1
    assert body[0]["name"] == "Liga 1"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_list_leagues_pagination_200() -> None:
    # query params page and pageSize paginate returned leagues
    user = User(id="user-1", username="test_user")
    leagues = [_make_sample_league(league_id=f"l-{i}", name=f"Liga {i}") for i in range(10)]
    mock_db = _make_mock_db(leagues)

    status_code, body = await _make_http_get(
        params={"page": 2, "pageSize": 3}, user=user, mock_db=mock_db
    )

    assert status_code == 200
    assert len(body) == 3
    assert body[0]["id"] == "l-3"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_list_leagues_pagination_snake_case_page_size_200() -> None:
    # query param page_size in snake_case also paginates returned leagues
    user = User(id="user-1", username="test_user")
    leagues = [_make_sample_league(league_id=f"l-{i}", name=f"Liga {i}") for i in range(10)]
    mock_db = _make_mock_db(leagues)

    status_code, body = await _make_http_get(
        params={"page": 2, "page_size": 3}, user=user, mock_db=mock_db
    )

    assert status_code == 200
    assert len(body) == 3
    assert body[0]["id"] == "l-3"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_list_leagues_swagger_ui_available() -> None:
    # swagger ui documentation is accessible
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/docs")
        assert res.status_code == 200


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_list_leagues_openapi_documentation() -> None:
    # openapi schema registers endpoint, parameters, description, and status codes
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/openapi.json")
        assert res.status_code == 200
        openapi = res.json()

    paths = openapi.get("paths", {})
    assert "/leagues" in paths

    get_spec = paths["/leagues"].get("get", {})
    assert get_spec is not None

    params = get_spec.get("parameters", [])
    param_names = [p.get("name") for p in params]
    assert "q" in param_names
    assert "page" in param_names
    assert "pageSize" in param_names

    assert "summary" in get_spec or "description" in get_spec

    responses = get_spec.get("responses", {})
    assert "200" in responses
    assert "401" in responses
