from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import BadRequestError
from futbot_server.main import app
from futbot_server.models import ClubStatistics
from futbot_server.models.user import User
from futbot_server.services.ranking import get_global_ranking_endpoint

# ------- HELPERS -------


def _mock_user(id: str) -> MagicMock:
    user = MagicMock()
    user.id = id
    user.username = f"name{id}"
    user.avatar_url = f"avatar{id}"
    return user


def _mock_club(id: str) -> MagicMock:
    club = MagicMock()
    club.id = id
    club.avatar_url = f"avatar{id}"
    club.name = f"name{id}"


def _make_club_statistics(
    club_id: str,
    wins: int,
    draws: int,
    losses: int,
    goals_for: int,
    goals_against: int,
    penalty_goals_for: int,
    penalty_goals_against: int,
) -> ClubStatistics:
    stats = MagicMock()

    stats.club_id = club_id
    stats.points = wins * 3 + draws
    stats.matches_played = wins + draws + losses
    stats.wins = wins
    stats.draws = draws
    stats.losses = losses
    stats.goals_for = goals_for
    stats.goals_against = goals_against
    stats.penalty_goals_for = penalty_goals_for
    stats.penalty_goals_against = penalty_goals_against

    return stats


# consulta htpp de behaviors_tests.py
# devuelve el status code y el json de la respuesta
async def _make_http_get(
    params: dict[str, Any] | None = None,
    user: User | None = None,
    mock_db: AsyncMock | None = None,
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
            response = await client.get("/ranking/global", params=params)
            return response.status_code, response.json()
    finally:
        app.dependency_overrides.clear()


# mockea una fila del join rankeado
def _make_ranking_row(
    position: int,
    club_id: str,
    name: str,
    points: int,
    wins: int,
    losses: int,
    goals_for: int,
    goals_against: int,
) -> MagicMock:
    row = MagicMock()
    row.position = position
    row.club_id = club_id
    row.name = name
    row.avatar_url = f"avatar{club_id}"
    row.points = points
    row.wins = wins
    row.losses = losses
    row.goals_for = goals_for
    row.goals_against = goals_against

    return row


# tenemos un db.scalars para contar resultados y un db.execute para obtener los items ordenados
def _make_ranking_db(total_items: int, rows: list[MagicMock]) -> AsyncMock:
    mock_db = AsyncMock()

    mock_db.scalar.return_value = total_items

    result = MagicMock()
    result.all.return_value = rows

    mock_db.execute.return_value = result

    return mock_db


# -----------------------------------
# test: GET /ranking/global
# ---------------------------------


# Caso paginas invalidas
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "page, page_size, expected_message",
    [
        (0, None, "page debe ser mayor o igual a 1"),
        (-1, None, "page debe ser mayor o igual a 1"),
        (1, 0, "pageSize debe ser mayor o igual a 1"),
        (1, -5, "pageSize debe ser mayor o igual a 1"),
    ],
)
async def test_club_ranking_invalid_pages_raise_bad_request(
    page: int, page_size: int | None, expected_message: str
) -> None:

    db = AsyncMock()

    with pytest.raises(BadRequestError) as exc_info:
        await get_global_ranking_endpoint(
            q=None,
            db=db,
            page=page,
            page_size=page_size,
            user=User(id="123"),
        )

    assert exc_info.value.status_code == 400
    assert expected_message in str(exc_info.value)

    # La validacion corta antes de tocar la base
    db.get.assert_not_called()
    db.execute.assert_not_called()


# test de caso feliz con http, sin q y sin paginacion


@pytest.mark.asyncio
async def test_route_ranking_happy_case_200() -> None:
    user = MagicMock()
    user.id = "user-1"
    user.club = MagicMock()
    user.club.id = "club-2"

    rows = [
        _make_ranking_row(1, "club-1", "Barcelona", 30, 10, 0, 40, 10),  # PRIMERO
        _make_ranking_row(2, "club-2", "Real Madrid", 24, 8, 2, 30, 15),  # SEGUNDO -> mi club
        _make_ranking_row(3, "club-3", "Atletico", 18, 6, 4, 20, 15),  # TERCERO
    ]

    db = _make_ranking_db(total_items=3, rows=rows)

    status_code, body = await _make_http_get(
        user=user,
        mock_db=db,
    )

    assert status_code == 200
    assert body["totalPages"] == 1
    assert len(body["items"]) == 3

    # Orden
    assert body["items"][0]["club_id"] == "club-1"
    assert body["items"][1]["club_id"] == "club-2"
    assert body["items"][2]["club_id"] == "club-3"

    # Posiciones
    assert body["items"][0]["position"] == 1
    assert body["items"][1]["position"] == 2
    assert body["items"][2]["position"] == 3

    # Puntos
    assert body["items"][0]["points"] == 30
    assert body["items"][1]["points"] == 24
    assert body["items"][2]["points"] == 18

    # Identificacion de club propio
    assert body["items"][0]["is_user_club"] is False
    assert body["items"][1]["is_user_club"] is True
    assert body["items"][2]["is_user_club"] is False

    # Campos de respuesta
    assert body["items"][0]["name"] == "Barcelona"
    assert body["items"][0]["avatar_url"] == "avatarclub-1"
    assert body["items"][0]["wins"] == 10
    assert body["items"][0]["losses"] == 0
    assert body["items"][0]["goals_for"] == 40
    assert body["items"][0]["goals_against"] == 10


# test de q: se aplica el filtro por nombre en la query
@pytest.mark.asyncio
async def test_ranking_q_applies_name_filter() -> None:
    user = MagicMock()
    user.club = None

    db = _make_ranking_db(total_items=0, rows=[])

    await get_global_ranking_endpoint(
        db=db,
        q="b",
        page=None,
        page_size=None,
        user=user,
    )

    query = str(db.execute.call_args[0][0]).upper()
    assert "LIKE" in query
