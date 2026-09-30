from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import NotFoundError
from futbot_server.main import app
from futbot_server.models.club import Club, Player
from futbot_server.models.user import User
from futbot_server.services.players import list_club_players_service

# Helpers


# Crea jugadores de prueba para usar en los distintos tests.
def _make_players(count: int) -> list[Player]:
    return [
        Player(
            id=f"p-{i}",
            club_id="c-1",
            behavior_id="b-1",
            name=f"P_{i}",
            number=i,
            power=60,
            agility=60,
            control=60,
            speed=60,
            strength=60,
        )
        for i in range(1, count + 1)
    ]


# Crea una base de datos simulada para los tests del service.
# Permite definir cuántos jugadores existen y cuáles devuelve la consulta.
def _make_mock_db(
    total: int = 0, players: list[Player] | None = None, owner_id: str = "u-owner"
) -> AsyncMock:
    mock_db = AsyncMock()
    mock_db.get.return_value = Club(id="c-1", owner_id=owner_id, name="Club Test")

    count_result = MagicMock()
    count_result.scalar_one.return_value = total

    items_result = MagicMock()
    items_result.scalars.return_value.all.return_value = players or []

    # La primera consulta es el COUNT y la segunda obtiene los jugadores.
    mock_db.execute.side_effect = [count_result, items_result]

    return mock_db


# Realiza un GET al endpoint de jugadores usando la aplicación de FastAPI.
# Permite probar las rutas sin levantar realmente el servidor.
async def _http_get(
    user: User | None = None,
    mock_db: AsyncMock | None = None,
    params: dict[str, Any] | None = None,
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
            response = await client.get(
                "/clubs/c-1/players",
                params=params,
            )
            return response.status_code, response.json()
    finally:
        # Limpia los overrides después de cada request.
        app.dependency_overrides.clear()


# Service tests
# Estos tests verifican directamente la lógica de list_club_players_service.


# Verifica que se lance NotFoundError cuando el club no existe.
@pytest.mark.asyncio
async def test_list_players_service_club_not_found() -> None:
    mock_db = AsyncMock()
    mock_db.get.return_value = None
    user = User(id="u-owner", username="owner")

    with pytest.raises(NotFoundError):
        await list_club_players_service(
            db=mock_db,
            club_id="c-x",
            user=user,
        )


# Verifica que behavior_id se incluya solamente cuando el usuario es dueño.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_id,expected",
    [("u-owner", "b-1"), ("u-other", None)],
)
async def test_list_players_service_behavior_only_for_owner(
    user_id: str,
    expected: str | None,
) -> None:
    mock_db = _make_mock_db(total=2, players=_make_players(2))
    user = User(id=user_id, username="user")

    result = await list_club_players_service(
        db=mock_db,
        club_id="c-1",
        user=user,
    )

    assert [p.number for p in result.players] == [1, 2]
    assert result.players[0].pacss.power == 60
    assert all(p.behavior_id == expected for p in result.players)


# Verifica que totalPages se calcule correctamente según
# la cantidad de jugadores y el tamaño de página.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "total,page_size,expected_pages",
    [(0, 50, 0), (5, 2, 3), (6, 2, 3), (50, 50, 1)],
)
async def test_list_players_service_total_pages(
    total: int,
    page_size: int,
    expected_pages: int,
) -> None:
    mock_db = _make_mock_db(total=total)
    user = User(id="u-owner", username="owner")

    result = await list_club_players_service(
        db=mock_db,
        club_id="c-1",
        user=user,
        page=1,
        page_size=page_size,
    )

    assert result.totalPages == expected_pages


# Verifica que el filtro por nombre se aplique solamente
# cuando q contiene texto distinto de espacios.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "q,has_filter",
    [("  ana ", True), (None, False), ("   ", False)],
)
async def test_list_players_service_name_filter(
    q: str | None,
    has_filter: bool,
) -> None:
    mock_db = _make_mock_db()
    user = User(id="u-owner", username="owner")

    await list_club_players_service(
        db=mock_db,
        club_id="c-1",
        user=user,
        q=q,
    )

    items_query = str(mock_db.execute.call_args_list[1][0][0])

    assert ("LIKE" in items_query.upper()) is has_filter


# HTTP Route tests (GET /clubs/{id}/players)
# Estos tests verifican el comportamiento de la API y sus códigos HTTP.


# Verifica que un usuario no autenticado reciba 401.
@pytest.mark.asyncio
async def test_list_players_route_unauthorized_401() -> None:
    status_code, body = await _http_get()

    assert status_code == 401
    assert body.get("error") == "UNAUTHORIZED"


# Verifica que la API devuelva 404 cuando el club no existe.
@pytest.mark.asyncio
async def test_list_players_route_club_not_found_404() -> None:
    mock_db = AsyncMock()
    mock_db.get.return_value = None

    status_code, body = await _http_get(
        user=User(id="u-owner", username="o"),
        mock_db=mock_db,
    )

    assert status_code == 404
    assert body.get("error") == "NOT_FOUND"


# Verifica una respuesta exitosa del endpoint para el dueño del club,
# incluyendo los jugadores, sus PACSS y totalPages.
@pytest.mark.asyncio
async def test_list_players_route_owner_success_200() -> None:
    mock_db = _make_mock_db(total=2, players=_make_players(2))

    status_code, body = await _http_get(
        user=User(id="u-owner", username="o"),
        mock_db=mock_db,
    )

    assert status_code == 200
    assert body["totalPages"] == 1
    assert body["players"][0] == {
        "id": "p-1",
        "name": "P_1",
        "number": 1,
        "pacss": {
            "power": 60,
            "agility": 60,
            "control": 60,
            "speed": 60,
            "strength": 60,
        },
        "behavior_id": "b-1",
    }


# Verifica que un usuario que no es dueño no reciba behavior_id.
@pytest.mark.asyncio
async def test_list_players_route_non_owner_omits_behavior_id_200() -> None:
    mock_db = _make_mock_db(total=2, players=_make_players(2))

    status_code, body = await _http_get(
        user=User(id="u-other", username="x"),
        mock_db=mock_db,
    )

    assert status_code == 200
    assert all("behavior_id" not in p for p in body["players"])


# Verifica que page y pageSize sean aceptados
# y que totalPages se calcule según pageSize.
@pytest.mark.asyncio
async def test_list_players_route_page_size_param_200() -> None:
    mock_db = _make_mock_db(total=5)

    status_code, body = await _http_get(
        user=User(id="u-owner", username="o"),
        mock_db=mock_db,
        params={"page": 2, "pageSize": 2},
    )

    assert status_code == 200
    assert body["totalPages"] == 3


# Verifica que FastAPI rechace valores inválidos de paginación.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "params",
    [{"page": 0}, {"pageSize": 0}, {"pageSize": 101}],
)
async def test_list_players_route_invalid_pagination_422(
    params: dict[str, int],
) -> None:
    status_code, body = await _http_get(
        user=User(id="u-owner", username="o"),
        mock_db=AsyncMock(),
        params=params,
    )

    assert status_code == 422
    assert body.get("error") == "VALIDATION_ERROR"
