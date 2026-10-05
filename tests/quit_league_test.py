from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import BadRequestError, NotFoundError, UnauthorizedError
from futbot_server.main import app
from futbot_server.models.club import Club
from futbot_server.models.competition import League, LeagueMembership
from futbot_server.models.enums import LeagueStatus
from futbot_server.models.user import User
from futbot_server.services.league import quit_league

# helpers


def _make_sample_league(
    league_id: str = "league-123",
    name: str = "Liga de Futbol",
    match_duration: int = 180,
    min_teams: int = 4,
    max_teams: int = 8,
    is_private: bool = False,
    status: LeagueStatus = LeagueStatus.PENDING,
    host_club_id: str = "club-host-1",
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
    )


def _make_mock_db(
    league: League | None = None,
    user_club: Club | None = None,
    membership: LeagueMembership | None = None,
) -> AsyncMock:
    mock_db = AsyncMock()

    def mock_get(entity: Any, ident: Any, *args: Any, **kwargs: Any) -> Any:
        if entity is League:
            return league
        return None

    mock_db.get.side_effect = mock_get

    def mock_execute(stmt: Any, *args: Any, **kwargs: Any) -> MagicMock:
        res = MagicMock()
        stmt_str = str(stmt).lower()
        if "clubs" in stmt_str:
            res.scalar_one_or_none.return_value = user_club
        elif "league_memberships" in stmt_str:
            res.scalar_one_or_none.return_value = membership
        else:
            res.scalar_one_or_none.return_value = None
        return res

    mock_db.execute.side_effect = mock_execute
    return mock_db


async def _make_http_delete(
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
            response = await client.delete(f"/leagues/{league_id}/quitLeague", headers=headers)
            try:
                body = response.json()
            except Exception:
                body = response.text
            return response.status_code, body
    finally:
        app.dependency_overrides.clear()


# service layer tests


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_quit_league_success() -> None:
    # valid non-host club quits pending league and deletes membership
    league = _make_sample_league(host_club_id="club-host-1", status=LeagueStatus.PENDING)
    user_club = Club(id="club-member-1", owner_id="user-1", name="Club Participante")
    membership = LeagueMembership(id="mem-1", league_id=league.id, club_id=user_club.id)
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=membership)

    await quit_league(db=mock_db, league_id=league.id, user_id="user-1")

    mock_db.delete.assert_called_once_with(membership)
    mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_quit_league_not_found() -> None:
    # non existent league raises not found error
    mock_db = _make_mock_db(league=None)

    with pytest.raises(NotFoundError) as exc_info:
        await quit_league(db=mock_db, league_id="non-existent", user_id="user-1")

    assert exc_info.value.status_code == 404
    assert exc_info.value.message == "La liga no existe"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("empty_id", ["", "   "])
async def test_quit_league_empty_id_raises_not_found(empty_id: str) -> None:
    # empty or whitespace league id raises not found error
    mock_db = _make_mock_db(league=None)

    with pytest.raises(NotFoundError) as exc_info:
        await quit_league(db=mock_db, league_id=empty_id, user_id="user-1")

    assert exc_info.value.status_code == 404
    assert exc_info.value.message == "La liga no existe"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_quit_league_user_without_club_raises_not_found() -> None:
    # user has no registered club
    league = _make_sample_league(host_club_id="club-host-1")
    mock_db = _make_mock_db(league=league, user_club=None)

    with pytest.raises(NotFoundError) as exc_info:
        await quit_league(db=mock_db, league_id=league.id, user_id="user-without-club")

    assert exc_info.value.status_code == 404
    assert exc_info.value.message == "No tenes club, por lo que no estas participando en esta liga"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_quit_league_not_participating_raises_not_found() -> None:
    # user club is not a member of the league
    league = _make_sample_league(host_club_id="club-host-1")
    user_club = Club(id="club-member-1", owner_id="user-1", name="Club Ajeno")
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=None)

    with pytest.raises(NotFoundError) as exc_info:
        await quit_league(db=mock_db, league_id=league.id, user_id="user-1")

    assert exc_info.value.status_code == 404
    assert exc_info.value.message == "No estas participando en esta liga"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_quit_league_in_progress_raises_bad_request() -> None:
    # league in progress cannot be quit
    league = _make_sample_league(host_club_id="club-host-1", status=LeagueStatus.IN_PROGRESS)
    user_club = Club(id="club-member-1", owner_id="user-1", name="Club Participante")
    membership = LeagueMembership(id="mem-1", league_id=league.id, club_id=user_club.id)
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=membership)

    with pytest.raises(BadRequestError) as exc_info:
        await quit_league(db=mock_db, league_id=league.id, user_id="user-1")

    assert exc_info.value.status_code == 400
    assert exc_info.value.message == "La liga ya inicio, no se puede abandonar"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_quit_league_host_cannot_quit_raises_unauthorized() -> None:
    # host cannot quit own league
    user_club = Club(id="club-host-1", owner_id="user-host", name="Club Host")
    league = _make_sample_league(host_club_id=user_club.id, status=LeagueStatus.PENDING)
    membership = LeagueMembership(id="mem-1", league_id=league.id, club_id=user_club.id)
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=membership)

    with pytest.raises(UnauthorizedError) as exc_info:
        await quit_league(db=mock_db, league_id=league.id, user_id="user-host")

    assert exc_info.value.status_code == 401
    assert exc_info.value.message == "El dueño de la liga no puede abandonar la liga"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_quit_league_finished_raises_bad_request() -> None:
    # finished league cannot be quit
    league = _make_sample_league(host_club_id="club-host-1", status=LeagueStatus.FINISHED)
    user_club = Club(id="club-member-1", owner_id="user-1", name="Club Participante")
    membership = LeagueMembership(id="mem-1", league_id=league.id, club_id=user_club.id)
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=membership)

    with pytest.raises(BadRequestError) as exc_info:
        await quit_league(db=mock_db, league_id=league.id, user_id="user-1")

    assert exc_info.value.status_code == 400
    assert exc_info.value.message == "La liga ya finalizo, no se puede abandonar"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_quit_league_validation_order_in_progress_before_host() -> None:
    # in progress validation takes precedence over host validation
    user_club = Club(id="club-host-1", owner_id="user-host", name="Club Host")
    league = _make_sample_league(host_club_id=user_club.id, status=LeagueStatus.IN_PROGRESS)
    membership = LeagueMembership(id="mem-1", league_id=league.id, club_id=user_club.id)
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=membership)

    with pytest.raises(BadRequestError) as exc_info:
        await quit_league(db=mock_db, league_id=league.id, user_id="user-host")

    assert exc_info.value.status_code == 400
    assert exc_info.value.message == "La liga ya inicio, no se puede abandonar"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_quit_league_validation_order_host_before_finished() -> None:
    # host validation takes precedence over finished validation
    user_club = Club(id="club-host-1", owner_id="user-host", name="Club Host")
    league = _make_sample_league(host_club_id=user_club.id, status=LeagueStatus.FINISHED)
    membership = LeagueMembership(id="mem-1", league_id=league.id, club_id=user_club.id)
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=membership)

    with pytest.raises(UnauthorizedError) as exc_info:
        await quit_league(db=mock_db, league_id=league.id, user_id="user-host")

    assert exc_info.value.status_code == 401
    assert exc_info.value.message == "El dueño de la liga no puede abandonar la liga"


# HTTP route tests with status codes


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_unauthorized_missing_token_401() -> None:
    # request without token returns 401
    status_code, body = await _make_http_delete(league_id="league-123")

    assert status_code == 401
    assert body["error"] == "UNAUTHORIZED"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_unauthorized_invalid_token_401() -> None:
    # request with invalid token returns 401
    headers = {"Authorization": "Bearer invalid.token.here"}
    status_code, body = await _make_http_delete(league_id="league-123", headers=headers)

    assert status_code == 401
    assert body["error"] == "UNAUTHORIZED"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_not_found_404() -> None:
    # non existent league returns 404
    user = User(id="user-1", username="test_user")
    mock_db = _make_mock_db(league=None)

    status_code, body = await _make_http_delete(
        league_id="non-existent-league", user=user, mock_db=mock_db
    )

    assert status_code == 404
    assert body["error"] == "NOT_FOUND"
    assert body["message"] == "La liga no existe"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_user_without_club_404() -> None:
    # user has no registered club returns 404
    user = User(id="user-1", username="test_user")
    league = _make_sample_league()
    mock_db = _make_mock_db(league=league, user_club=None)

    status_code, body = await _make_http_delete(league_id=league.id, user=user, mock_db=mock_db)

    assert status_code == 404
    assert body["error"] == "NOT_FOUND"
    assert body["message"] == "No tenes club, por lo que no estas participando en esta liga"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_not_participating_404() -> None:
    # user club is not a member returns 404
    user = User(id="user-1", username="test_user")
    league = _make_sample_league()
    user_club = Club(id="club-1", owner_id=user.id, name="Club 1")
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=None)

    status_code, body = await _make_http_delete(league_id=league.id, user=user, mock_db=mock_db)

    assert status_code == 404
    assert body["error"] == "NOT_FOUND"
    assert body["message"] == "No estas participando en esta liga"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_in_progress_bad_request_400() -> None:
    # league in progress returns 400
    user = User(id="user-1", username="test_user")
    league = _make_sample_league(status=LeagueStatus.IN_PROGRESS)
    user_club = Club(id="club-1", owner_id=user.id, name="Club 1")
    membership = LeagueMembership(id="mem-1", league_id=league.id, club_id=user_club.id)
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=membership)

    status_code, body = await _make_http_delete(league_id=league.id, user=user, mock_db=mock_db)

    assert status_code == 400
    assert body["error"] == "BAD_REQUEST"
    assert body["message"] == "La liga ya inicio, no se puede abandonar"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_host_unauthorized_401() -> None:
    # host trying to quit returns 401
    user = User(id="user-host", username="host_user")
    user_club = Club(id="club-host-1", owner_id=user.id, name="Club Host")
    league = _make_sample_league(host_club_id=user_club.id, status=LeagueStatus.PENDING)
    membership = LeagueMembership(id="mem-1", league_id=league.id, club_id=user_club.id)
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=membership)

    status_code, body = await _make_http_delete(league_id=league.id, user=user, mock_db=mock_db)

    assert status_code == 401
    assert body["error"] == "UNAUTHORIZED"
    assert body["message"] == "El dueño de la liga no puede abandonar la liga"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_finished_bad_request_400() -> None:
    # finished league returns 400
    user = User(id="user-1", username="test_user")
    league = _make_sample_league(host_club_id="club-other", status=LeagueStatus.FINISHED)
    user_club = Club(id="club-1", owner_id=user.id, name="Club 1")
    membership = LeagueMembership(id="mem-1", league_id=league.id, club_id=user_club.id)
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=membership)

    status_code, body = await _make_http_delete(league_id=league.id, user=user, mock_db=mock_db)

    assert status_code == 400
    assert body["error"] == "BAD_REQUEST"
    assert body["message"] == "La liga ya finalizo, no se puede abandonar"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_success_200() -> None:
    # valid non-host club quits pending league returns 200
    user = User(id="user-1", username="test_user")
    league = _make_sample_league(host_club_id="club-other", status=LeagueStatus.PENDING)
    user_club = Club(id="club-1", owner_id=user.id, name="Club 1")
    membership = LeagueMembership(id="mem-1", league_id=league.id, club_id=user_club.id)
    mock_db = _make_mock_db(league=league, user_club=user_club, membership=membership)

    status_code, _ = await _make_http_delete(league_id=league.id, user=user, mock_db=mock_db)

    assert status_code == 200


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_swagger_ui_available() -> None:
    # swagger ui documentation is accessible
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/docs")
        assert res.status_code == 200


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_quit_league_openapi_documentation() -> None:
    # openapi schema registers endpoint, parameters, description, and status codes
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/openapi.json")
        assert res.status_code == 200
        openapi = res.json()

    paths = openapi.get("paths", {})
    assert "/leagues/{id}/quitLeague" in paths

    delete_spec = paths["/leagues/{id}/quitLeague"].get("delete", {})
    assert delete_spec is not None

    # parameters check (path param 'id')
    params = delete_spec.get("parameters", [])
    id_param = next(
        (p for p in params if p.get("name") == "id" and p.get("in") == "path"),
        None,
    )
    assert id_param is not None
    assert id_param.get("required") is True

    # description / summary check
    assert "summary" in delete_spec or "description" in delete_spec

    # return status codes check
    responses = delete_spec.get("responses", {})
    assert "200" in responses
    assert "400" in responses
    assert "401" in responses
    assert "404" in responses
