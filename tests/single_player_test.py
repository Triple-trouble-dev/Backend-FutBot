from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import NotFoundError
from futbot_server.main import app
from futbot_server.models.club import Club, Player
from futbot_server.models.user import User
from futbot_server.services.players import get_player_service

# Helpers


# Crea un jugador de prueba, permitiendo elegir si está activo.
def _make_player(is_active: bool = True) -> Player:
    return Player(
        id="p-1",
        club_id="c-1",
        behavior_id="b-1",
        name="Messi",
        number=10,
        power=70,
        agility=60,
        control=80,
        speed=50,
        strength=40,
        is_active=is_active,
    )


# Crea una base de datos simulada para los tests.
# db.get devuelve los resultados en el orden indicado.
def _make_mock_db(*get_results: Player | Club | None) -> AsyncMock:
    mock_db = AsyncMock()
    mock_db.get.side_effect = list(get_results)
    return mock_db


# Crea un club de prueba.
def _make_club() -> Club:
    return Club(id="c-1", owner_id="u-owner", name="Club Test")


# Realiza un GET al endpoint /players/{id} usando la aplicación de FastAPI.
# Permite probar la ruta sin levantar el servidor.
async def _http_get(
    user: User | None = None,
    mock_db: AsyncMock | None = None,
) -> tuple[int, dict[str, Any]]:
    async def _get_user() -> User | None:
        return user

    async def _get_db() -> AsyncGenerator[AsyncMock | None, None]:
        yield mock_db

    # Reemplaza temporalmente las dependencias reales por mocks.
    if user is not None:
        app.dependency_overrides[get_current_user] = _get_user

    if mock_db is not None:
        app.dependency_overrides[get_db_session] = _get_db

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.get("/players/p-1")
            return response.status_code, response.json()
    finally:
        # Limpia los overrides después de cada request.
        app.dependency_overrides.clear()


# Service tests
# Estos tests verifican directamente la lógica de get_player_service.


# Verifica que se lance NotFoundError si el jugador no existe
# o si está dado de baja.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "db_results",
    [(None,), (_make_player(is_active=False),)],
)
async def test_get_player_service_not_found(
    db_results: tuple[Player | None],
) -> None:
    mock_db = _make_mock_db(*db_results)
    user = User(id="u-owner", username="owner")

    with pytest.raises(NotFoundError):
        await get_player_service(
            db=mock_db,
            player_id="p-1",
            user=user,
        )

    # No consulta el club porque el jugador ya fue descartado.
    assert mock_db.get.call_count == 1


# Verifica que behavior_id se incluya solamente si el usuario es dueño.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_id,expected",
    [("u-owner", "b-1"), ("u-other", None)],
)
async def test_get_player_service_behavior_only_for_owner(
    user_id: str,
    expected: str | None,
) -> None:
    mock_db = _make_mock_db(_make_player(), _make_club())
    user = User(id=user_id, username="user")

    result = await get_player_service(
        db=mock_db,
        player_id="p-1",
        user=user,
    )

    assert (result.id, result.name, result.number) == ("p-1", "Messi", 10)

    assert result.pacss.model_dump() == {
        "power": 70,
        "agility": 60,
        "control": 80,
        "speed": 50,
        "strength": 40,
    }

    assert result.behavior_id == expected


# HTTP Route tests (GET /players/{id})
# Estos tests verifican el comportamiento de la API y sus códigos HTTP.


# Verifica que un usuario no autenticado reciba 401.
@pytest.mark.asyncio
async def test_get_player_route_unauthorized_401() -> None:
    status_code, body = await _http_get()

    assert status_code == 401
    assert body.get("error") == "UNAUTHORIZED"


# Verifica que la API devuelva 404 si el jugador no existe.
@pytest.mark.asyncio
async def test_get_player_route_not_found_404() -> None:
    status_code, body = await _http_get(
        user=User(id="u-owner", username="owner"),
        mock_db=_make_mock_db(None),
    )

    assert status_code == 404
    assert body.get("error") == "NOT_FOUND"


# Verifica una respuesta exitosa y que behavior_id
# dependa de si el usuario es dueño del club.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_id,has_behavior",
    [("u-owner", True), ("u-other", False)],
)
async def test_get_player_route_success_200(
    user_id: str,
    has_behavior: bool,
) -> None:
    mock_db = _make_mock_db(_make_player(), _make_club())

    status_code, body = await _http_get(
        user=User(id=user_id, username="u"),
        mock_db=mock_db,
    )

    assert status_code == 200
    assert body["name"] == "Messi"
    assert body["pacss"]["control"] == 80
    assert ("behavior_id" in body) is has_behavior
