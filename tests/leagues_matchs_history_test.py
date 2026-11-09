from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import BadRequestError
from futbot_server.main import app
from futbot_server.models import Club, League, User
from futbot_server.models.competition import Match
from futbot_server.models.enums import MatchStatus
from futbot_server.services.league import get_league_matches_endpoint

# -----------------------------------------
# Test de endpoint: GET /leagues/{id}/matches
# -----------------------------------------

# ----------- Auxiliares ----------------------


def _make_club(club_id: str, name: str) -> Club:
    club = Club(
        id=club_id,
        owner_id=f"owner-{club_id}",
        name=name,
        avatar_url=f"url/{club_id}",
    )
    return club


def _make_league_match(
    match_id: str,
    round_number: int,
    home_club: Club,
    away_club: Club,
    status: MatchStatus,
    home_score: int | None = None,
    away_score: int | None = None,
    home_penalty_score: int | None = None,
    away_penalty_score: int | None = None,
) -> Match:

    match = Match(
        id=match_id,
        league_id="league-1",
        status=status,
        round=round_number,
        home_club_id=home_club.id,
        away_club_id=away_club.id,
        home_club=home_club,
        away_club=away_club,
        home_score=home_score,
        away_score=away_score,
        home_penalty_score=home_penalty_score,
        away_penalty_score=away_penalty_score,
    )

    return match


# bd falsa
def _make_league_matches_db(
    league: League,
    total_matches: int,
    matches: list[Match],
) -> AsyncMock:

    # Para consulta de paginacion
    count_result = MagicMock()
    count_result.scalar_one.return_value = total_matches

    # Para consulta de obtener partidos
    matches_result = MagicMock()
    matches_result.scalars.return_value.all.return_value = matches

    # Bd falsa
    mock_db = AsyncMock()
    mock_db.get.return_value = league  # 1. Liga
    mock_db.execute.side_effect = [
        count_result,  # 2. count de paginacion
        matches_result,  # 3. los partidos
    ]

    return mock_db


# http reciclada de behaviors.py
async def _make_http_request(
    method: str,
    path: str,
    *,
    json: dict[str, Any] | None = None,
    user: User | None = None,
    mock_db: AsyncMock | None = None,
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
            response = await client.request(method, path, json=json)
            try:
                body = response.json()
            except ValueError:
                body = None
            return response.status_code, body
    finally:
        app.dependency_overrides.clear()


# -----------------------------------------
# TESTS
# -----------------------------------------


# Caso feliz + consulta HTTP sin paginación
@pytest.mark.asyncio
async def test_route_league_matches_200() -> None:

    user = User(id="u-1", username="test_user")

    league = League(
        id="league-1",
        name="Liga Argentina",
        host_club_id="club-1",
    )

    home_club = _make_club("club-1", "Mi Club")
    away_club = _make_club("club-2", "Rival")

    # Partido finalizado: ronda 2, resultado 3-1 y definido por penales.
    m1 = _make_league_match(
        match_id="m-1",
        round_number=2,
        home_club=home_club,
        away_club=away_club,
        status=MatchStatus.FINISHED,
        home_score=3,
        away_score=1,
        home_penalty_score=4,
        away_penalty_score=2,
    )

    # Partido programado: ronda 1, todavía sin resultado.
    m2 = _make_league_match(
        match_id="m-2",
        round_number=1,
        home_club=away_club,
        away_club=home_club,
        status=MatchStatus.SCHEDULED,
    )

    mock_db = _make_league_matches_db(
        league=league,
        total_matches=2,
        matches=[m1, m2],
    )

    status_code, body = await _make_http_request(
        method="GET",
        path="/leagues/league-1/matches",
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 200

    # Paginación
    assert body["totalPages"] == 1
    assert len(body["items"]) == 2

    first = body["items"][0]
    second = body["items"][1]

    # Partido finalizado
    assert first["match_id"] == "m-1"
    assert first["round"] == 2
    assert first["status"] == "finished"
    assert first["by_penalties"] is True

    assert first["home_club"]["club_id"] == "club-1"
    assert first["home_club"]["name"] == "Mi Club"

    assert first["away_club"]["club_id"] == "club-2"
    assert first["away_club"]["name"] == "Rival"

    assert first["result"] == {
        "home_score": 3,
        "away_score": 1,
    }

    # Partido programado
    assert second["match_id"] == "m-2"
    assert second["round"] == 1
    assert second["status"] == "scheduled"
    assert second["by_penalties"] is False
    assert second["result"] is None

    assert second["home_club"]["club_id"] == "club-2"
    assert second["away_club"]["club_id"] == "club-1"

    # Verificaciones de acceso a DB
    mock_db.get.assert_called_once()
    assert mock_db.execute.call_count == 2


# Un parametrize de paginas invalidas


@pytest.mark.parametrize(
    ("page", "page_size", "expected_message"),
    [
        (0, 10, "page debe ser mayor o igual a 1"),
        (-1, 10, "page debe ser mayor o igual a 1"),
        (1, 0, "pageSize debe ser mayor o igual a 1"),
        (1, -1, "pageSize debe ser mayor o igual a 1"),
    ],
)
@pytest.mark.asyncio
async def test_get_league_matches_invalid_pagination(
    page: int,
    page_size: int,
    expected_message: str,
) -> None:
    mock_db = AsyncMock()

    with pytest.raises(BadRequestError, match=expected_message):
        await get_league_matches_endpoint(
            db=mock_db,
            league_id="league-1",
            page=page,
            page_size=page_size,
        )

    mock_db.get.assert_not_called()
    mock_db.execute.assert_not_called()
