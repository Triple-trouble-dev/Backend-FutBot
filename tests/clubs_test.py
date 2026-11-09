from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from futbot_server.main import app
from futbot_server.models.club import Club
from futbot_server.models.competition import League, Match
from futbot_server.models.enums import MatchStatus, MatchType
from futbot_server.models.user import User
from futbot_server.schemas.club import PlayerCreateRequest
from futbot_server.services.club import create_player, get_match_history_from_club_endpoint


# ---------------------------------------------------------------------------------
# create_player (service)
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_player_success():
    club = MagicMock(id="club-1", owner_id="user-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.return_value = club

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = mock_result

    data = PlayerCreateRequest(
        name="Messi",
        number=10,
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
    )

    player = await create_player(mock_db, data, "club-1", user)

    assert player.club_id == "club-1"
    assert player.number == 10
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_player_club_not_found():
    # club no existe
    mock_db = AsyncMock()
    mock_db.get.return_value = None

    data = PlayerCreateRequest(
        name="Messi",
        number=10,
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
    )

    with pytest.raises(NotFoundError) as exc_info:
        await create_player(mock_db, data, "club-inexistente", MagicMock(id="user-1"))

    mock_db.add.assert_not_called()
    print("\n##### test_create_player_club_not_found #####")
    print(exc_info.value)
    print("\n############################################")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_player_user_is_not_owner():
    club = MagicMock(id="club-1", owner_id="otro-usuario")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.return_value = club

    data = PlayerCreateRequest(
        name="Messi",
        number=10,
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
    )

    with pytest.raises(ForbiddenError):
        await create_player(mock_db, data, "club-1", user)

    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_player_duplicate_number():
    # ya hay un jugador con ese número
    club = MagicMock(id="club-1", owner_id="user-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.return_value = club
    mock_db.add = MagicMock()  # add es síncrono

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()
    mock_db.execute.return_value = mock_result

    data = PlayerCreateRequest(
        name="Messi",
        number=10,
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
    )

    with pytest.raises(ConflictError):
        await create_player(mock_db, data, "club-1", user)

    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------------
# PlayerCreateRequest (schema)
# ---------------------------------------------------------------------------------
def test_player_create_request_rejects_out_of_range_pacss():
    with pytest.raises(ValidationError) as exc_info:
        PlayerCreateRequest(
            name="Messi",
            number=10,
            power=150,
            agility=60,
            control=60,
            speed=60,
            strength=60,
        )
    print("\n##### test_player_create_request_rejects_out_of_range_pacss #####")
    print(exc_info.value)
    print("\n############################################")


def test_player_create_request_rejects_wrong_pacss_sum():
    with pytest.raises(ValidationError) as exc_info:
        PlayerCreateRequest(
            name="Messi",
            number=10,
            power=20,
            agility=20,
            control=20,
            speed=20,
            strength=20,
        )
    print("\n##### test_player_create_request_rejects_wrong_pacss_sum #####")
    print(exc_info.value)
    print("\n############################################")


# -----------------------------------------------------
# GET/clubs/{id}/matches
# ---------------------------------------------------

# ----- Auxiliares ----------


def _make_club(club_id: str, name: str) -> Club:
    club = Club(
        id=club_id,
        owner_id=f"owner-{club_id}",
        name=name,
        avatar_url=f"avatar-{club_id}",
        primary_color="#000000",
        secondary_color="#00000F",
    )
    return club


def _make_match(
    match_id: str,
    home_club_id: str,
    away_club_id: str,
    status: MatchStatus,
    league_id: str | None = None,
    home_score: int | None = None,
    away_score: int | None = None,
) -> Match:
    if league_id is not None:
        match_type = MatchType.LEAGUE
    else:
        match_type = MatchType.FRIENDLY

    match = Match(
        id=match_id,
        league_id=league_id,
        type=match_type,
        status=status,
        home_club_id=home_club_id,
        away_club_id=away_club_id,
        home_score=home_score,
        away_score=away_score,
    )

    return match


def _make_history_db(
    club: Club | None,
    total_items: int,
    matches: list[Match],
    rivals: list[Club],
    leagues: list[League],
) -> AsyncMock:
    count_result = MagicMock()
    count_result.scalar_one.return_value = total_items

    matches_result = MagicMock()
    matches_result.scalars.return_value.all.return_value = matches

    rivals_result = MagicMock()
    rivals_result.scalars.return_value.all.return_value = rivals

    leagues_result = MagicMock()
    leagues_result.scalars.return_value.all.return_value = leagues

    mock_db = AsyncMock()
    mock_db.get.return_value = club
    mock_db.execute.side_effect = [
        count_result,
        matches_result,
        rivals_result,
        leagues_result,
    ]
    return mock_db


# consulta htpp de behaviors_tests.py
# devuelve el status code y el json de la respuesta
async def _make_http_get(
    club_id: str,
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
            response = await client.get(f"/clubs/{club_id}/matches", params=params)
            return response.status_code, response.json()
    finally:
        app.dependency_overrides.clear()


# TESTS


# Caso feliz con http + filtro status
@pytest.mark.asyncio
async def test_route_club_matches_with_status_filter_200() -> None:
    user = User(id="u-1", username="test_user")
    club = _make_club("club-1", "Mi Club")
    league = League(id="league-1", name="Liga Argentina")

    # m1: partido de liga, el club es LOCAL (3-1)
    # m2: amistoso, el club es VISITANTE (0-2)
    m1 = _make_match(
        "m-1", "club-1", "club-2", MatchStatus.FINISHED, "league-1", home_score=3, away_score=1
    )
    m2 = _make_match(
        "m-2", "club-3", "club-1", MatchStatus.FINISHED, None, home_score=0, away_score=2
    )
    rivals = [_make_club("club-2", "Rival Uno"), _make_club("club-3", "Rival Dos")]

    # 25 partidos en total con pageSize=10 -> 3 paginas
    mock_db = _make_history_db(club, 25, [m1, m2], rivals, [league])

    status_code, body = await _make_http_get(
        "club-1",
        params={"status": "finished", "page": 1, "pageSize": 10},
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 200
    assert body["totalPages"] == 3
    assert len(body["items"]) == 2

    first = body["items"][0]
    second = body["items"][1]

    assert first["match_id"] == "m-1"
    assert second["match_id"] == "m-2"

    # Club local en partido de liga: rival correcto, liga y resultado
    assert first["opponent_club"]["id"] == "club-2"
    assert first["opponent_club"]["name"] == "Rival Uno"
    assert first["league_id"] == "league-1"
    assert first["league_name"] == "Liga Argentina"
    assert first["type"] == "league"
    assert first["status"] == "finished"
    assert first["match_result"] == {"club_score": 3, "opponent_score": 1}

    # Club visitante en amistoso: rival correcto, sin liga y resultado invertido
    assert second["opponent_club"]["id"] == "club-3"
    assert second["opponent_club"]["name"] == "Rival Dos"
    assert second["league_id"] is None
    assert second["league_name"] is None
    assert second["type"] == "friendly"
    assert second["match_result"] == {"club_score": 2, "opponent_score": 0}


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
async def test_club_matches_invalid_pages_raise_bad_request(
    page: int, page_size: int | None, expected_message: str
) -> None:
    user = User(id="u-1", username="test_user")
    db = AsyncMock()

    with pytest.raises(BadRequestError) as exc_info:
        await get_match_history_from_club_endpoint(
            db=db,
            id="club-1",
            status=None,
            page=page,
            page_size=page_size,
            current_user=user,
        )

    assert exc_info.value.status_code == 400
    assert expected_message in str(exc_info.value)

    # La validacion corta antes de tocar la base
    db.get.assert_not_called()
    db.execute.assert_not_called()


# Caso el club no existe
# Club inexistente
@pytest.mark.asyncio
async def test_club_matches_club_not_found() -> None:
    user = User(id="u-1", username="test_user")
    db = AsyncMock()
    db.get.return_value = None  # db.get(Club, id) no encuentra el club

    with pytest.raises(NotFoundError) as exc_info:
        await get_match_history_from_club_endpoint(
            db=db,
            id="club-inexistente",
            status=None,
            page=None,
            page_size=10,
            current_user=user,
        )

    assert exc_info.value.status_code == 404
    assert "El club no existe" in str(exc_info.value)

    # Corta antes de contar o traer partidos
    db.execute.assert_not_called()
