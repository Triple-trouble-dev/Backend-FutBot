from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import (
    ConflictError,
    NotFoundError,
    ValidationError,
)
from futbot_server.main import app
from futbot_server.models.club import Club, Lineup
from futbot_server.models.competition import League, LeagueMembership
from futbot_server.models.enums import LeagueStatus, LineupRole
from futbot_server.models.user import User
from futbot_server.schemas.lineup import LineupSchema, StarterPlayerSchema
from futbot_server.services.league import change_league_lineup_service, get_club_league_lineup


# Helpers
def _make_sample_league(status: LeagueStatus = LeagueStatus.IN_PROGRESS) -> League:
    return League(
        id="league-123",
        name="Liga Argentina de Robótica",
        match_duration=180,
        min_teams=4,
        max_teams=8,
        is_private=False,
        status=status,
        host_club_id="club-host-1",
    )


def _make_sample_lineup_schema() -> LineupSchema:
    return LineupSchema(
        formation="1-1-1",
        starters=[
            StarterPlayerSchema(id="p1", order=1),
            StarterPlayerSchema(id="p2", order=2),
            StarterPlayerSchema(id="p3", order=3),
        ],
        substitutes=["p4", "p5"],
    )


# ---------------------------------------------------------------------------------
# Tests de Service Layer
# ---------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_club_league_lineup_success() -> None:
    # 1. Preparación
    mock_db = AsyncMock()

    # Mock de la membresía
    membership = MagicMock(lineup_id="lineup-1")
    mock_membership_result = MagicMock()
    mock_membership_result.scalar_one_or_none.return_value = membership

    # Mock del lineup base
    lineup = MagicMock(positions="1-1-1")
    mock_db.get.return_value = lineup

    # Mock de los jugadores
    p1 = MagicMock(player_id="p1", role=LineupRole.STARTER, order=1)
    p2 = MagicMock(player_id="p2", role=LineupRole.STARTER, order=2)
    p3 = MagicMock(player_id="p3", role=LineupRole.STARTER, order=3)
    p4 = MagicMock(player_id="s1", role=LineupRole.SUBSTITUTE, order=1)
    p5 = MagicMock(player_id="s2", role=LineupRole.SUBSTITUTE, order=2)

    mock_players_result = MagicMock()
    mock_players_result.scalars.return_value.all.return_value = [p1, p2, p3, p4, p5]

    # Configurar db.execute para que devuelva primero la membresía y luego los jugadores
    mock_db.execute.side_effect = [mock_membership_result, mock_players_result]

    # 2. Ejecución
    result = await get_club_league_lineup(db=mock_db, league_id="league-1", club_id="club-1")

    # 3. Verificaciones
    assert isinstance(result, LineupSchema)
    assert result.formation == "1-1-1"
    assert len(result.starters) == 3
    assert result.starters[0].id == "p1"
    assert result.starters[0].order == 1
    assert result.substitutes == ["s1", "s2"]


@pytest.mark.asyncio
async def test_get_club_league_lineup_membership_not_found() -> None:
    mock_db = AsyncMock()

    # Membresía no encontrada
    mock_membership_result = MagicMock()
    mock_membership_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = mock_membership_result

    with pytest.raises(NotFoundError) as exc_info:
        await get_club_league_lineup(db=mock_db, league_id="league-1", club_id="club-1")

    assert "El club no está participando en esta liga" in str(exc_info.value.message)


@pytest.mark.asyncio
async def test_get_club_league_lineup_lineup_not_found() -> None:
    mock_db = AsyncMock()

    # Membresía encontrada
    membership = MagicMock(lineup_id="lineup-1")
    mock_membership_result = MagicMock()
    mock_membership_result.scalar_one_or_none.return_value = membership
    mock_db.execute.return_value = mock_membership_result

    # Lineup no encontrado
    mock_db.get.return_value = None

    with pytest.raises(NotFoundError) as exc_info:
        await get_club_league_lineup(db=mock_db, league_id="league-1", club_id="club-1")

    assert "No se encontró la alineación registrada" in str(exc_info.value.message)


@pytest.mark.asyncio
@patch("futbot_server.services.league.check_league_existance")
@patch("futbot_server.services.league.get_club_from_user")
@patch("futbot_server.services.league.validate_lineup")
@patch("futbot_server.services.league.get_club_league_lineup")
async def test_change_league_lineup_success(
    mock_get_old_lineup: AsyncMock,
    mock_validate_lineup: AsyncMock,
    mock_get_club: AsyncMock,
    mock_check_league: AsyncMock,
) -> None:
    # Preparación
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    user = User(id="user-1", username="test")
    club = Club(id="club-1", lineup_id="default-lineup-id")
    league = _make_sample_league(status=LeagueStatus.IN_PROGRESS)

    mock_check_league.return_value = league
    mock_get_club.return_value = club

    # Simulamos que el club está inscripto y obtenemos su membership
    membership = LeagueMembership(
        id="mem-1", league_id=league.id, club_id=club.id, lineup_id="old-lineup-id"
    )
    mock_db_result = MagicMock()
    mock_db_result.scalars.return_value.all.return_value = [
        club.id
    ]  # Para la validación de inscriptos
    mock_db_result.scalar_one_or_none.return_value = (
        membership  # Para cuando busquemos el membership real
    )
    mock_db.execute.return_value = mock_db_result

    new_lineup_schema = _make_sample_lineup_schema()
    mock_get_old_lineup.return_value = new_lineup_schema

    # Ejecución
    await change_league_lineup_service(
        league_id=league.id,
        lineup=new_lineup_schema,
        db=mock_db,
        current_user=user,
    )

    # Verificaciones
    mock_validate_lineup.assert_awaited_once_with(mock_db, new_lineup_schema, club)

    # Verificamos que se agregan los nuevos registros (Lineup + 3 titulares + 2 suplentes = 6 add)
    assert mock_db.add.call_count == 6
    added_items = [call.args[0] for call in mock_db.add.call_args_list]

    # El primero debe ser el nuevo Lineup
    assert isinstance(added_items[0], Lineup)
    assert added_items[0].positions == "1-1-1"

    # Verificamos que se actualizó la membresía para apuntar al nuevo lineup (simulamos el cambio)
    # y que el lineup del club NO se modificó
    assert club.lineup_id == "default-lineup-id"

    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
@patch("futbot_server.services.league.check_league_existance")
async def test_change_league_lineup_league_finished_409(
    mock_check_league: AsyncMock,
) -> None:
    # Liga en estado FINISHED debe fallar con ConflictError
    mock_db = AsyncMock()
    user = User(id="user-1")
    league = _make_sample_league(status=LeagueStatus.FINISHED)
    mock_check_league.return_value = league

    with pytest.raises(ConflictError) as exc_info:
        await change_league_lineup_service(
            league_id=league.id,
            lineup=_make_sample_lineup_schema(),
            db=mock_db,
            current_user=user,
        )

    assert "La liga ya termino" in str(exc_info.value.message)
    mock_db.commit.assert_not_called()


@pytest.mark.asyncio
@patch("futbot_server.services.league.check_league_existance")
@patch("futbot_server.services.league.get_club_from_user")
async def test_change_league_lineup_club_not_enrolled(
    mock_get_club: AsyncMock,
    mock_check_league: AsyncMock,
) -> None:
    # Club no se encuentra en enrolled_club_ids
    mock_db = AsyncMock()
    user = User(id="user-1")
    club = Club(id="club-1")

    mock_check_league.return_value = _make_sample_league()
    mock_get_club.return_value = club

    mock_db_result = MagicMock()
    mock_db_result.scalars.return_value.all.return_value = ["otro-club-id"]
    mock_db.execute.return_value = mock_db_result

    with pytest.raises(ConflictError) as exc_info:
        await change_league_lineup_service(
            league_id="league-123",
            lineup=_make_sample_lineup_schema(),
            db=mock_db,
            current_user=user,
        )

    assert exc_info.value.status_code == 409
    mock_db.commit.assert_not_called()


@pytest.mark.asyncio
@patch("futbot_server.services.league.check_league_existance")
@patch("futbot_server.services.league.get_club_from_user")
@patch("futbot_server.services.league.validate_lineup")
async def test_change_league_lineup_invalid_lineup_rules_422(
    mock_validate_lineup: AsyncMock,
    mock_get_club: AsyncMock,
    mock_check_league: AsyncMock,
) -> None:
    # Si validate_lineup falla, debe propagar ValidationError
    mock_db = AsyncMock()
    user = User(id="user-1")
    club = Club(id="club-1")

    mock_check_league.return_value = _make_sample_league()
    mock_get_club.return_value = club

    mock_db_result = MagicMock()
    mock_db_result.scalars.return_value.all.return_value = [club.id]
    mock_db.execute.return_value = mock_db_result

    # Simulamos que la validación falla (ej: jugador no pertenece al club o no tiene comportamiento)
    mock_validate_lineup.side_effect = ValidationError(message="Alineación inválida")

    with pytest.raises(ValidationError) as exc_info:
        await change_league_lineup_service(
            league_id="league-123",
            lineup=_make_sample_lineup_schema(),
            db=mock_db,
            current_user=user,
        )

    assert exc_info.value.status_code == 422
    mock_db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
# Tests de HTTP Route (PUT /leagues/{id}/lineup)
# ---------------------------------------------------------------------------------


async def _make_http_put_lineup(
    league_id: str,
    payload: dict[str, Any],
    user: User | None = None,
) -> tuple[int, Any]:
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
    else:
        app.dependency_overrides.pop(get_current_user, None)

    # Mockeamos la base de datos de manera global para la ruta
    mock_db = AsyncMock()

    async def _override_db():
        yield mock_db

    app.dependency_overrides[get_db_session] = _override_db

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.put(f"/leagues/{league_id}/lineup", json=payload)
            return response.status_code, response.json()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
@patch("futbot_server.api.routes.leagues.change_league_lineup_service")
async def test_route_change_league_lineup_success_200(mock_service: AsyncMock) -> None:
    user = User(id="user-1", username="test")
    payload = {
        "formation": "1-1-1",
        "starters": [{"id": "p1", "order": 1}, {"id": "p2", "order": 2}, {"id": "p3", "order": 3}],
        "substitutes": ["p4"],
    }

    status_code, body = await _make_http_put_lineup(
        league_id="league-123",
        payload=payload,
        user=user,
    )

    assert status_code == 200
    mock_service.assert_awaited_once()


@pytest.mark.asyncio
@patch("futbot_server.api.routes.leagues.change_league_lineup_service")
async def test_route_change_league_lineup_not_found_404(mock_service: AsyncMock) -> None:
    user = User(id="user-1")
    mock_service.side_effect = NotFoundError(message="La liga no existe")

    status_code, body = await _make_http_put_lineup(
        league_id="league-invalid",
        payload={"formation": "1-1-1", "starters": [], "substitutes": []},
        user=user,
    )

    assert status_code == 404
    assert body.get("error") == "NOT_FOUND"


@pytest.mark.asyncio
@patch("futbot_server.api.routes.leagues.change_league_lineup_service")
async def test_route_change_league_lineup_conflict_409(mock_service: AsyncMock) -> None:
    user = User(id="user-1")
    mock_service.side_effect = ConflictError(message="La liga ya termino")

    status_code, body = await _make_http_put_lineup(
        league_id="league-finished",
        payload={"formation": "1-1-1", "starters": [], "substitutes": []},
        user=user,
    )

    assert status_code == 409
    assert body.get("error") == "CONFLICT"


@pytest.mark.asyncio
async def test_route_change_league_lineup_schema_validation_422() -> None:
    user = User(id="user-1")

    # Enviamos un payload inválido (faltan starters obligatorios, etc.)
    invalid_payload = {
        "formation": "no-existe",
        # starters no provistos
    }

    status_code, body = await _make_http_put_lineup(
        league_id="league-123",
        payload=invalid_payload,
        user=user,
    )

    assert status_code == 422
    assert body.get("error") == "VALIDATION_ERROR"
    assert "Datos inválidos" in body.get("message", "")
