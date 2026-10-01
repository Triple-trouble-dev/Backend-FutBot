from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest

from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import ForbiddenError, NotFoundError, UnauthorizedError
from futbot_server.models.club import Club
from futbot_server.models.player import Player
from futbot_server.services.players import get_player_for_owner, list_players_club, update_behavior


# ---------------------------------------------------------------------------------
# get_player_for_owner
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_player_for_owner_success():
    player = MagicMock(club_id="club-1")
    club = MagicMock(owner_id="user-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, club]  # 1° get -> jugador, 2° get -> club

    result = await get_player_for_owner(mock_db, "player-1", user)

    assert result is player
    mock_db.get.assert_any_call(Player, "player-1")
    mock_db.get.assert_any_call(Club, "club-1")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_player_for_owner_player_not_found():
    # el jugador no existe
    mock_db = AsyncMock()
    mock_db.get.side_effect = [None]

    with pytest.raises(NotFoundError):
        await get_player_for_owner(mock_db, "player-1", MagicMock())


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_player_for_owner_club_not_found():
    # el jugador existe pero el club no
    player = MagicMock(club_id="club-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, None]

    with pytest.raises(NotFoundError):
        await get_player_for_owner(mock_db, "player-1", MagicMock())


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_player_for_owner_user_is_not_owner():
    # el club es de otro usuario
    player = MagicMock(club_id="club-1")
    club = MagicMock(owner_id="otro-usuario")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, club]

    with pytest.raises(ForbiddenError):
        await get_player_for_owner(mock_db, "player-1", user)


# ---------------------------------------------------------------------------------
# update_behavior
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_update_behavior_success():
    # todo válido, el comportamiento es del mismo club que el jugador
    player = MagicMock(club_id="club-1", behavior_id=None)
    club = MagicMock(owner_id="user-1")
    behavior = MagicMock(club_id="club-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, club, behavior]

    result = await update_behavior("behavior-1", mock_db, "player-1", user)

    assert result.behavior_id == "behavior-1"
    mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_update_behavior_behavior_not_found():
    # el comportamiento no existe
    player = MagicMock(club_id="club-1", behavior_id="viejo")
    club = MagicMock(owner_id="user-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, club, None]

    with pytest.raises(NotFoundError):
        await update_behavior("behavior-1", mock_db, "player-1", user)

    assert player.behavior_id == "viejo"  # no cambió
    mock_db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_update_behavior_behavior_from_other_club():
    # el comportamiento pertenece a otro club
    player = MagicMock(club_id="club-1", behavior_id="viejo")
    club = MagicMock(owner_id="user-1")
    behavior = MagicMock(club_id="club-2")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, club, behavior]

    with pytest.raises(NotFoundError):
        await update_behavior("behavior-1", mock_db, "player-1", user)

    assert player.behavior_id == "viejo"
    mock_db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
# get_current_user
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_user_invalid_token():
    # formato inválido de token jwt
    mock_db = AsyncMock()

    with pytest.raises(UnauthorizedError):
        await get_current_user(token="esto-no-es-un-jwt-valido", db=mock_db)

    mock_db.get.assert_not_called()  # ni siquiera debería llegar a consultar la base


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_user_expired_token():
    # token valido vencido. Se simula que jwt.decode detecta un token vencido
    mock_db = AsyncMock()

    with (
        patch(
            "futbot_server.core.security.jwt.decode",
            side_effect=jwt.ExpiredSignatureError,
        ),
        pytest.raises(UnauthorizedError),
    ):
        await get_current_user(token="cualquier-token", db=mock_db)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_user_payload_without_sub():
    # El token decodifica bien, pero el payload no tiene la clave 'sub'
    mock_db = AsyncMock()

    with (
        patch(
            "futbot_server.core.dependecies.decode_access_token",
            return_value={"jti": "algun-id", "exp": 9999999999},  # sin "sub"
        ),
        pytest.raises(UnauthorizedError),
    ):
        await get_current_user(token="token-valido-pero-incompleto", db=mock_db)

    mock_db.get.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_user_user_not_found():
    # El token es válido y trae un 'sub', pero ese user_id no existe

    mock_db = AsyncMock()
    mock_db.get.return_value = None

    with (
        patch(
            "futbot_server.core.dependecies.decode_access_token",
            return_value={"sub": "user-inexistente", "jti": "algun-id"},
        ),
        pytest.raises(UnauthorizedError),
    ):
        await get_current_user(token="token-valido", db=mock_db)


# --- Utilidad para sortear el bloqueo de Pydantic con MagicMock ---
class MockPlayerModel:
    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)


# ---------------------------------------------------------------------------------
# Tests para GET /clubs/{id}/players (Capa de Servicio)
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_club_players_success():
    mock_db = AsyncMock()
    user = MagicMock(id="user-1")

    # 1. Simulamos validación inicial (db.get)
    mock_db.get.return_value = MagicMock(owner_id="user-1")

    # 2. Simulamos total de items (db.execute -> scalar_one)
    mock_count_result = MagicMock()
    mock_count_result.scalar_one.return_value = 2

    # 3. Usamos la clase MockPlayerModel en lugar de MagicMock para Pydantic
    player1 = MockPlayerModel(
        id="p1",
        name="Lionel",
        club_id="club-1",
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
        is_active=True,
        number=10,
        behavior_id=None,
    )
    player2 = MockPlayerModel(
        id="p2",
        name="Cristiano",
        club_id="club-1",
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
        is_active=True,
        number=7,
        behavior_id="behav-1",
    )

    mock_items_result = MagicMock()
    mock_items_result.scalars().all.return_value = [player1, player2]

    # Asignamos las llamadas consecutivas a db.execute
    mock_db.execute.side_effect = [mock_count_result, mock_items_result]

    result = await list_players_club(
        mock_db, club_id="club-1", page=1, page_size=10, q=None, user=user
    )

    assert result.meta.totalItems == 2
    assert len(result.data) == 2
    assert result.data[0].name == "Lionel"


@pytest.mark.asyncio
async def test_list_club_players_club_not_found():
    mock_db = AsyncMock()
    user = MagicMock(id="user-1")

    # El club no existe (falla en la validación inicial)
    mock_db.get.return_value = None

    with pytest.raises(NotFoundError):
        await list_players_club(
            mock_db, club_id="club-inexistente", page=1, page_size=10, q=None, user=user
        )


# ---------------------------------------------------------------------------------
# Tests para GET /players/{id} (Capa de Endpoint / HTTP)
# ---------------------------------------------------------------------------------


@pytest.mark.asyncio
@patch("futbot_server.api.routes.players.get_players_by_id")
async def test_get_player_detail_returns_pacss_and_behavior(
    mock_get_player, async_client, auth_headers
):
    # Usamos la clase MockPlayerModel que creamos antes
    mock_player = MockPlayerModel(
        id="player-1",
        club_id="club-1",
        behavior_id="behavior-123",
        name="Jugador Estrella",
        number=10,
        power=85,
        agility=80,
        control=90,
        speed=75,
        strength=70,
        is_active=True,
    )
    mock_get_player.return_value = mock_player

    # Usamos async_client y agregamos await
    response = await async_client.get("/players/player-1", headers=auth_headers)

    assert response.status_code == 200
    data = response.json()

    assert data["name"] == "Jugador Estrella"
    assert data["behavior_id"] == "behavior-123"
    assert data["power"] == 85


# --- Test 2 ---
@pytest.mark.asyncio
@patch("futbot_server.api.routes.players.get_players_by_id")
async def test_get_player_detail_not_found_endpoint(mock_get_player, async_client, auth_headers):
    # Simulamos que el servicio interno explota porque no encuentra al jugador
    mock_get_player.side_effect = NotFoundError("Jugador no encontrado")

    # Usamos async_client y agregamos await
    response = await async_client.get("/players/jugador-fantasma", headers=auth_headers)

    assert response.status_code == 404
