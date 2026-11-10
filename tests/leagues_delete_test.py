from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from futbot_server.main import app
from futbot_server.models.club import Club
from futbot_server.models.enums import LeagueStatus
from futbot_server.models.user import User
from futbot_server.services.league import delete_not_started_league_endpoint

# --------------------------------
# Tests: DELETE /leagues/{id}
# --------------------------------

# -------------- Auxiliares -----------


# Usuario con o sin club
def _make_user(club_id: str | None) -> User:
    user = User(id="user-1", username="test-user")
    if club_id is not None:
        user.club = Club(id=club_id, owner_id=user.id, name="club")

    return user


# Liga false con membeship, cada membeship con su lineup
def _make_league_to_delete(
    status: LeagueStatus,
    host_club_id: str,
    lineup_ids: list[str],
) -> MagicMock:

    # Creo una membeship con cada lineup que me pasaron en la lista
    membeships = []
    for lineup_id in lineup_ids:
        membeships.append(MagicMock(lineup_id=lineup_id))

    # Armo la liga
    league = MagicMock(
        status=status,
        host_club_id=host_club_id,
        memberships=membeships,
    )

    return league


# bd false: db.get devuelve la liga (check_league_existance),
# db.refresh carga las relaciones y se hace un execute: delete de lineup
def _make_delete_db(league: MagicMock | None) -> AsyncMock:
    mock_db = AsyncMock()

    # La liga se obtiene con db.get
    mock_db.get.return_value = league

    # El unico execute es el delete de lineups (no necesita resultado)
    mock_db.execute.side_effect = [MagicMock()]

    return mock_db


# consulta htpp de behaviors_tests.py
# devuelve el status code y el json de la respuesta
async def _make_http_delete(
    league_id: str,
    user: User,
    mock_db: AsyncMock,
) -> tuple[int, Any]:

    def _override_user() -> User:
        return user

    async def _override_db() -> AsyncGenerator[AsyncMock, None]:
        yield mock_db

    app.dependency_overrides[get_current_user] = _override_user
    app.dependency_overrides[get_db_session] = _override_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.delete(f"/leagues/{league_id}")
            try:
                body = response.json()
            except ValueError:
                body = None
            return response.status_code, body
    finally:
        app.dependency_overrides.clear()


# ---------- TESTS ---------------

# Plan de tests:


# Caso feliz con pedido http: borra la liga, hace flush, borra los lineups y commitea
@pytest.mark.asyncio
async def test_route_delete_league_success_200() -> None:
    user = _make_user("id-club-host")
    league = _make_league_to_delete(
        status=LeagueStatus.PENDING,
        host_club_id="id-club-host",
        lineup_ids=["lineup-1", "lineup-2", "lineup-3"],
    )
    mock_db = _make_delete_db(league)

    status_code, _ = await _make_http_delete("league-1", user=user, mock_db=mock_db)

    assert status_code == 200
    mock_db.delete.assert_awaited_once_with(league)
    mock_db.flush.assert_awaited_once()
    # 1 execute: el delete de los lineups
    assert mock_db.execute.await_count == 1
    mock_db.commit.assert_awaited_once()


# La liga no existe
@pytest.mark.asyncio
async def test_delete_league_not_found() -> None:
    user = _make_user("id-club-host")
    mock_db = _make_delete_db(None)

    with pytest.raises(NotFoundError) as exc_info:
        await delete_not_started_league_endpoint(mock_db, "no-va-a-existir", user)

    assert exc_info.value.status_code == 404
    mock_db.delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


# user.club es None: no puede ser el anfitrion
@pytest.mark.asyncio
async def test_delete_league_user_without_club_forbidden() -> None:
    user = _make_user(None)
    league = _make_league_to_delete(
        status=LeagueStatus.PENDING,
        host_club_id="club-host",
        lineup_ids=["lineup-1"],
    )
    mock_db = _make_delete_db(league)

    with pytest.raises(ForbiddenError) as exc_info:
        await delete_not_started_league_endpoint(mock_db, "league-1", user)

    assert exc_info.value.status_code == 403
    mock_db.delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


# El usuario no es dueño de la liga
@pytest.mark.asyncio
async def test_delete_league_user_not_host_forbidden() -> None:
    user = _make_user("club-otro")
    league = _make_league_to_delete(
        status=LeagueStatus.PENDING,
        host_club_id="club-host",
        lineup_ids=["lineup-1"],
    )
    mock_db = _make_delete_db(league)

    with pytest.raises(ForbiddenError) as exc_info:
        await delete_not_started_league_endpoint(mock_db, "league-1", user)

    assert exc_info.value.status_code == 403
    mock_db.delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


# La liga no esta pending
@pytest.mark.asyncio
@pytest.mark.parametrize("status", [LeagueStatus.IN_PROGRESS, LeagueStatus.FINISHED])
async def test_delete_league_not_pending_conflict(status: LeagueStatus) -> None:
    user = _make_user("club-host")
    league = _make_league_to_delete(
        status=status,
        host_club_id="club-host",
        lineup_ids=["lineup-1"],
    )
    mock_db = _make_delete_db(league)

    with pytest.raises(ConflictError) as exc_info:
        await delete_not_started_league_endpoint(mock_db, "league-1", user)

    assert exc_info.value.status_code == 409
    mock_db.delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
