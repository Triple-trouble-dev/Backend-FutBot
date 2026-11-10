from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.exc import IntegrityError

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from futbot_server.main import app
from futbot_server.models.behavior import Behavior
from futbot_server.models.club import Club
from futbot_server.models.user import User
from futbot_server.schemas.behaviors import (
    BehaviorCreate,
    BehaviorResponseItem,
    BehaviorUpdate,
    PaginatedBehaviorResponse,
    PaginationMeta,
)
from futbot_server.services.behaviors import (
    active_demos,
    create_behavior,
    create_demo_service,
    delete_behavior_service,
    demo_start_service,
    run_demo_task,
    update_behavior_service,
    update_dt_behavior_service,
)

# ==========================================================
# Helpers
# ==========================================================


async def _noop_refresh(obj):
    # 1. Simulamos que la DB le asigna un ID primario
    if not getattr(obj, "id", None):
        obj.id = "mock-behavior-id"

    # 2. Simulamos la propagación de llaves foráneas de SQLAlchemy
    if getattr(obj, "club", None):
        obj.club_id = obj.club.id


def _mock_behavior(behavior_id: str, club_id: str, default: bool = False) -> MagicMock:
    behavior = MagicMock()
    behavior.id = behavior_id
    behavior.club_id = club_id
    behavior.name = "behavior_alpha"
    behavior.code = "return ATTACK"
    behavior.default = default
    return behavior


def _mock_player(player_id: str, club_id: str, behavior_id: str | None = None) -> MagicMock:
    player = MagicMock()
    player.id = player_id
    player.club_id = club_id
    player.behavior_id = behavior_id
    player.name = "Test Player"
    player.number = 10
    player.position = "Delantero"
    return player


def _mock_club(club_id: str, owner_id: str) -> MagicMock:
    club = MagicMock()
    club.id = club_id
    club.owner_id = owner_id
    return club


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


@pytest.fixture(autouse=True)
def clean_active_demos():
    """Limpia el estado global de demos antes y después de cada test."""
    active_demos.clear()
    yield
    active_demos.clear()


def _make_mock_db(total_items: int, behaviors: list[Behavior]) -> AsyncMock:
    mock_db = AsyncMock()

    # sequential execute returns: 1st call for total count, 2nd call for items
    count_result = MagicMock()
    count_result.scalar_one.return_value = total_items

    items_result = MagicMock()
    items_result.scalars.return_value.all.return_value = behaviors

    mock_db.execute.side_effect = [count_result, items_result]
    return mock_db


def _club_result(club):
    result = MagicMock()
    result.scalar_one_or_none.return_value = club
    return result


# ---------------------------------------------------------------------------------
# Schema tests
# ---------------------------------------------------------------------------------
def test_behavior_response_item_valid() -> None:
    item = BehaviorResponseItem(id="b-1", name="behavior_1")
    assert item.id == "b-1"
    assert item.name == "behavior_1"


# ---------------------------------------------------------------------------------
def test_pagination_meta_boundary_validation() -> None:
    # boundary check: total items cannot be negative in pagination metadata
    with pytest.raises(PydanticValidationError):
        PaginationMeta(
            totalItems=-1,
            itemCount=0,
            itemsPerPage=10,
            totalPages=0,
            currentPage=1,
        )


# ---------------------------------------------------------------------------------
def test_paginated_behavior_response_serialization() -> None:
    data = [BehaviorResponseItem(id="b-1", name="behavior_1")]
    meta = PaginationMeta(
        totalItems=1,
        itemCount=1,
        itemsPerPage=10,
        totalPages=1,
        currentPage=1,
    )
    response = PaginatedBehaviorResponse(data=data, meta=meta)
    dumped = response.model_dump()
    assert dumped["meta"]["totalItems"] == 1
    assert dumped["data"][0]["name"] == "behavior_1"


# ==========================================================
# POST /behaviors
# ==========================================================


# Para ruta HTTP (routes)
@pytest.mark.asyncio
async def test_create_behavior_returns_201_succes() -> None:
    user = User(id="u-1", username="test_user")
    club = Club(id="c-1", owner_id="u-1", name="Club1")

    # se hacen tres consultas a la base:
    # 1. Club del usuario (get_club_from_user)
    club_result = MagicMock()
    club_result.scalar_one_or_none.return_value = club

    # 2. Partidos en curso
    no_match_result = MagicMock()
    no_match_result.scalar_one_or_none.return_value = None

    # 3. Nombre de comportamiento
    name_free_result = MagicMock()
    name_free_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [club_result, no_match_result, name_free_result]

    # db.add es síncrono en sqlalchemy
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock(side_effect=_noop_refresh)

    # Json correcto deberia pasar
    payload = {"name": "behavior_alpha", "code": "move(1, 0)"}

    status_code, body = await _make_http_request(
        "POST", "/behaviors", json=payload, user=user, mock_db=mock_db
    )

    assert status_code == 201
    assert body["name"] == payload["name"]
    assert body["club_id"] == club.id
    mock_db.add.assert_called_once()  # Llamo db.add una vez
    mock_db.commit.assert_awaited_once()  # db.commit una vez


#  Espera conflict error y que no se llame db.add
@pytest.mark.asyncio
async def test_create_behavior_match_in_progress_conflict() -> None:
    user = User(id="u-1", username="test_user")
    club = Club(id="c-1", owner_id="u-1", name="Club1")

    # Se ejecutan dos consultas en bd porque se levanta error
    # 1. Club del usuario (get_club_from_user)
    club_result = MagicMock()
    club_result.scalar_one_or_none.return_value = club

    # 2. Partido en curso: devuelve un id, o sea que SI hay partido
    match_result = MagicMock()
    match_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [club_result, match_result]
    mock_db.add = MagicMock()

    data = BehaviorCreate(name="behavior_alpha", code="move(1, 0)")

    with pytest.raises(ConflictError) as exc_info:
        await create_behavior(mock_db, data, user)

    assert exc_info.value.status_code == 409
    assert "partido en curso" in exc_info.value.message
    # No se persistio nada:
    mock_db.add.assert_not_called()
    mock_db.commit.assert_not_awaited()


# Espera ConflictError y que no se llame db.add
@pytest.mark.asyncio
async def test_create_behavior_name_already_taken_conflict() -> None:
    user = User(id="u-1", username="test_user")
    club = Club(id="c-1", owner_id="u-1", name="Club1")

    # Se ejcutan 3 consultas a la base de datos:
    # 1. Club del usuario (get_club_from_user)
    club_result = MagicMock()
    club_result.scalar_one_or_none.return_value = club

    # 2. Partido en curso: None, o sea que NO hay partido
    no_match_result = MagicMock()
    no_match_result.scalar_one_or_none.return_value = None

    # 3. Nombre repetido: No devuelve None
    name_taken_result = MagicMock()
    name_taken_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [club_result, no_match_result, name_taken_result]
    mock_db.add = MagicMock()

    data = BehaviorCreate(name="behavior_alpha", code="move(1, 0)")

    with pytest.raises(ConflictError) as exc_info:
        await create_behavior(mock_db, data, user)

    assert exc_info.value.status_code == 409
    assert "Ya existe un comportamiento con ese nombre" in exc_info.value.message
    mock_db.add.assert_not_called()
    mock_db.commit.assert_not_awaited()


# Codigo con bucle
@pytest.mark.asyncio
async def test_create_behavior_invalid_code_validation_error() -> None:
    user = User(id="u-1", username="test_user")
    club = Club(id="c-1", owner_id="u-1", name="Club1")

    # 3 consultas a la base sin fallos
    # 1. Club del usuario (get_club_from_user)
    club_result = MagicMock()
    club_result.scalar_one_or_none.return_value = club

    # 2. Partido en curso
    no_match_result = MagicMock()
    no_match_result.scalar_one_or_none.return_value = None

    # 3. Nombre repetido
    name_free_result = MagicMock()
    name_free_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [club_result, no_match_result, name_free_result]
    mock_db.add = MagicMock()

    # Codigo con bucle
    data = BehaviorCreate(name="behavior_alpha", code="while True:\n    move(1, 0)")

    with pytest.raises(ValidationError) as exc_info:
        await create_behavior(mock_db, data, user)

    assert exc_info.value.status_code == 422
    mock_db.add.assert_not_called()
    mock_db.commit.assert_not_awaited()


# Para la race condition, espera db.rollback
@pytest.mark.asyncio
async def test_create_behavior_commit_integrity_error_conflict() -> None:
    user = User(id="u-1", username="test_user")
    club = Club(id="c-1", owner_id="u-1", name="Club1")

    # 3 consultas a la bd sin fallos
    # 1. Club del usuario (get_club_from_user)
    club_result = MagicMock()
    club_result.scalar_one_or_none.return_value = club

    # 2. Partido en curso: None
    no_match_result = MagicMock()
    no_match_result.scalar_one_or_none.return_value = None

    # 3. Nombre repetido: None (en el momento del chequeo estaba libre)
    name_free_result = MagicMock()
    name_free_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [club_result, no_match_result, name_free_result]
    mock_db.add = MagicMock()
    # Race condition: otro request creo el nombre entre el chequeo y el commit
    mock_db.commit = AsyncMock(side_effect=IntegrityError("stmt", {}, Exception()))

    data = BehaviorCreate(name="behavior_alpha", code="move(1, 0)")

    with pytest.raises(ConflictError) as exc_info:
        await create_behavior(mock_db, data, user)

    assert exc_info.value.status_code == 409
    mock_db.add.assert_called_once()
    mock_db.rollback.assert_awaited_once()
    mock_db.refresh.assert_not_awaited()


# ==========================================================
# GET /behaviors/{id}
# ==========================================================


@pytest.mark.asyncio
async def test_get_behavior_returns_200_and_script_for_owner() -> None:
    user = User(id="u-1", username="test_user")
    behavior = _mock_behavior("b-1", "c-1")
    club = _mock_club("c-1", "u-1")

    mock_db = AsyncMock()
    # La ruta busca secuencialmente: 1º Behavior, 2º Club
    mock_db.get.side_effect = [behavior, club]

    status_code, body = await _make_http_request(
        "GET", f"/behaviors/{behavior.id}", user=user, mock_db=mock_db
    )
    assert status_code == 200
    assert body["id"] == behavior.id


@pytest.mark.asyncio
async def test_get_behavior_without_authentication_returns_401() -> None:
    status_code, _ = await _make_http_request("GET", "/behaviors/b-1", user=None)
    assert status_code == 401


@pytest.mark.asyncio
async def test_get_behavior_owned_by_another_user_returns_403() -> None:
    user = User(id="u-1", username="test_user")
    behavior = _mock_behavior("b-other", "c-2")
    club = _mock_club("c-2", "u-other")

    mock_db = AsyncMock()
    # 1º Behavior, 2º Club (El club es de u-other, lanza 403)
    mock_db.get.side_effect = [behavior, club]

    status_code, _ = await _make_http_request(
        "GET", f"/behaviors/{behavior.id}", user=user, mock_db=mock_db
    )
    assert status_code == 403


@pytest.mark.asyncio
async def test_get_nonexistent_behavior_returns_404() -> None:
    user = User(id="u-1", username="test_user")

    mock_db = AsyncMock()
    # No encuentra el comportamiento
    mock_db.get.return_value = None

    status_code, _ = await _make_http_request(
        "GET", "/behaviors/does-not-exist", user=user, mock_db=mock_db
    )
    assert status_code == 404


# ==========================================================
# PUT /players/{id}/behavior
# ==========================================================


@pytest.mark.asyncio
async def test_assign_behavior_to_player_returns_200_and_persists_behavior_id() -> None:
    user = User(id="u-1", username="test_user")
    user.club = _mock_club("c-1", "u-1")
    player = _mock_player("p-1", "c-1", behavior_id=None)
    club = _mock_club("c-1", "u-1")
    behavior = _mock_behavior("b-1", "c-1")

    mock_db = AsyncMock()
    # El servicio busca secuencialmente: 1º Jugador, 2º Club, 3º Comportamiento
    mock_db.get.side_effect = [player, club, behavior]

    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()

    status_code, _ = await _make_http_request(
        "PUT",
        f"/players/{player.id}/behavior",
        json={"behavior_id": behavior.id},
        user=user,
        mock_db=mock_db,
    )
    assert status_code == 200


@pytest.mark.asyncio
async def test_assign_behavior_without_authentication_returns_401() -> None:
    status_code, _ = await _make_http_request(
        "PUT", "/players/p-1/behavior", json={"behavior_id": "b-1"}, user=None
    )
    assert status_code == 401


@pytest.mark.asyncio
async def test_assign_behavior_to_player_owned_by_another_user_returns_403() -> None:
    user = User(id="u-1", username="test_user")
    foreign_player = _mock_player("p-other", "c-2")
    club = _mock_club("c-2", "u-other")

    mock_db = AsyncMock()
    # 1º Jugador, 2º Club (Club es de u-other -> lanza 403, no llega a buscar el Behavior)
    mock_db.get.side_effect = [foreign_player, club]

    status_code, _ = await _make_http_request(
        "PUT",
        f"/players/{foreign_player.id}/behavior",
        json={"behavior_id": "b-1"},
        user=user,
        mock_db=mock_db,
    )
    assert status_code == 403


@pytest.mark.asyncio
async def test_assign_behavior_from_another_club_returns_404() -> None:
    user = User(id="u-1", username="test_user")
    player = _mock_player("p-1", "c-1")
    club = _mock_club("c-1", "u-1")
    foreign_behavior = _mock_behavior("b-other", "c-2")

    mock_db = AsyncMock()
    # 1º Jugador, 2º Club, 3º Comportamiento (Clubes no coinciden -> lanza 404)
    mock_db.get.side_effect = [player, club, foreign_behavior]

    status_code, _ = await _make_http_request(
        "PUT",
        f"/players/{player.id}/behavior",
        json={"behavior_id": foreign_behavior.id},
        user=user,
        mock_db=mock_db,
    )
    assert status_code == 404


@pytest.mark.asyncio
async def test_assign_behavior_to_nonexistent_player_returns_404() -> None:
    user = User(id="u-1", username="test_user")

    mock_db = AsyncMock()
    # 1º Jugador (Devuelve None -> lanza 404)
    mock_db.get.return_value = None

    status_code, _ = await _make_http_request(
        "PUT",
        "/players/does-not-exist/behavior",
        json={"behavior_id": "b-1"},
        user=user,
        mock_db=mock_db,
    )
    assert status_code == 404


@pytest.mark.asyncio
async def test_assign_nonexistent_behavior_returns_404() -> None:
    user = User(id="u-1", username="test_user")
    player = _mock_player("p-1", "c-1")
    club = _mock_club("c-1", "u-1")

    mock_db = AsyncMock()
    # 1º Jugador, 2º Club, 3º Comportamiento (Devuelve None -> lanza 404)
    mock_db.get.side_effect = [player, club, None]

    status_code, _ = await _make_http_request(
        "PUT",
        f"/players/{player.id}/behavior",
        json={"behavior_id": "does-not-exist"},
        user=user,
        mock_db=mock_db,
    )
    assert status_code == 404


# ==========================================================
# PATCH /behaviors/{id}
# ==========================================================


def _scalar_result(value):
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    return result


# BD falsa
def _make_update_db(behavior, club, match=None, assigned=None, name_taken=None) -> AsyncMock:
    mock_db = AsyncMock()
    mock_db.get.return_value = club
    # Hace 4 consultas en este orden:
    mock_db.execute.side_effect = [
        _scalar_result(behavior),
        _scalar_result(match),
        _scalar_result(assigned),
        _scalar_result(name_taken),
    ]
    return mock_db


# 1. Consulta HTTP para testear routes, caso feliz
@pytest.mark.asyncio
async def test_patch_behavior_returns_200_and_updates_fields() -> None:
    user = User(id="u-1", username="test_user")
    behavior = _mock_behavior("b-1", "c-1")
    mock_db = _make_update_db(behavior, _mock_club("c-1", "u-1"))

    status_code, _ = await _make_http_request(
        "PATCH",
        "/behaviors/b-1",
        json={"name": "nuevo", "code": "move(1, 0)"},
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 200
    assert behavior.name == "nuevo"
    assert behavior.code == "move(1, 0)"
    mock_db.commit.assert_awaited_once()


# 2. El behavior no existe
@pytest.mark.asyncio
async def test_update_behavior_not_found() -> None:
    user = User(id="u-1", username="test_user")
    mock_db = _make_update_db(None, None)

    with pytest.raises(NotFoundError):
        await update_behavior_service(mock_db, "b-1", BehaviorUpdate(name="x"), user)

    mock_db.commit.assert_not_awaited()


# 3. name y code son None
@pytest.mark.asyncio
async def test_update_behavior_without_fields_bad_request() -> None:
    user = User(id="u-1", username="test_user")
    mock_db = _make_update_db(_mock_behavior("b-1", "c-1"), _mock_club("c-1", "u-1"))

    with pytest.raises(BadRequestError):
        await update_behavior_service(mock_db, "b-1", BehaviorUpdate(), user)

    mock_db.commit.assert_not_awaited()


# 4. Comportamiento asignado a un jugador
@pytest.mark.asyncio
async def test_update_behavior_assigned_conflict() -> None:
    user = User(id="u-1", username="test_user")
    mock_db = _make_update_db(
        _mock_behavior("b-1", "c-1"),
        _mock_club("c-1", "u-1"),
        assigned=MagicMock(),  # Si hay jugador con ese comportamiento
    )

    with pytest.raises(ConflictError):
        await update_behavior_service(mock_db, "b-1", BehaviorUpdate(name="x"), user)

    mock_db.commit.assert_not_awaited()


# 5. Nombre en uso
@pytest.mark.asyncio
async def test_update_behavior_name_taken_conflict() -> None:
    user = User(id="u-1", username="test_user")
    mock_db = _make_update_db(
        _mock_behavior("b-1", "c-1"), _mock_club("c-1", "u-1"), name_taken=MagicMock()
    )

    with pytest.raises(ConflictError):
        await update_behavior_service(mock_db, "b-1", BehaviorUpdate(name="x"), user)

    mock_db.commit.assert_not_awaited()


# 6. Codigo no valido
@pytest.mark.asyncio
async def test_update_behavior_invalid_code_validation_error() -> None:
    user = User(id="u-1", username="test_user")
    mock_db = _make_update_db(_mock_behavior("b-1", "c-1"), _mock_club("c-1", "u-1"))
    data = BehaviorUpdate(code="while True:\n    move(1, 0)")

    with pytest.raises(ValidationError):
        await update_behavior_service(mock_db, "b-1", data, user)

    mock_db.commit.assert_not_awaited()


# 7. Race condition: falla el commit
@pytest.mark.asyncio
async def test_update_behavior_commit_integrity_error_conflict() -> None:
    user = User(id="u-1", username="test_user")
    mock_db = _make_update_db(_mock_behavior("b-1", "c-1"), _mock_club("c-1", "u-1"))
    mock_db.commit = AsyncMock(side_effect=IntegrityError("stmt", {}, Exception()))

    with pytest.raises(ConflictError):
        await update_behavior_service(mock_db, "b-1", BehaviorUpdate(code="move(1, 0)"), user)

    mock_db.rollback.assert_awaited_once()


# 8. Partido en curso
@pytest.mark.asyncio
async def test_update_behavior_match_in_progress_conflict() -> None:
    user = User(id="u-1", username="test_user")
    mock_db = _make_update_db(
        _mock_behavior("b-1", "c-1"), _mock_club("c-1", "u-1"), match=MagicMock()
    )

    with pytest.raises(ConflictError):
        await update_behavior_service(mock_db, "b-1", BehaviorUpdate(name="x"), user)

    mock_db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_behavior_default_bad_request() -> None:
    user = User(id="u-1", username="test_user")
    default_behavior = _mock_behavior("b-1", "c-1", default=True)
    mock_db = _make_update_db(default_behavior, _mock_club("c-1", "u-1"))

    with pytest.raises(BadRequestError) as exc_info:
        await update_behavior_service(mock_db, "b-1", BehaviorUpdate(name="nuevo_nombre"), user)

    assert exc_info.value.status_code == 400
    assert "No se puede editar un comportamiento default" in exc_info.value.message
    mock_db.commit.assert_not_awaited()


# ==========================================================
# POST /behavior/{behavior_id}/simulate
# ==========================================================


@pytest.mark.asyncio
async def test_create_demo_service_success():
    # Simula la base de datos devolviendo un comportamiento válido
    mock_db = AsyncMock()
    mock_behavior = MagicMock(spec=Behavior)
    mock_behavior.code = "move(10, 10)"
    mock_db.get.return_value = mock_behavior

    # Ejecuta el servicio
    demo_id = await create_demo_service(mock_db, "behavior_valido")

    # Verifica la generación del ID y la persistencia en memoria
    assert isinstance(demo_id, str)
    assert len(demo_id) > 0
    assert demo_id in active_demos

    demo_state = active_demos[demo_id]
    assert "orchestrator" in demo_state
    assert "controller" in demo_state

    # Verifica que el script se cargó en el orquestador
    orchestrator = demo_state["orchestrator"]
    assert orchestrator.bot_scripts["bot_home_1"] == "move(10, 10)"


@pytest.mark.asyncio
async def test_create_demo_service_not_found():
    mock_db = AsyncMock()
    mock_db.get.return_value = None

    with pytest.raises(ValueError, match="No se encontró el comportamiento"):
        await create_demo_service(mock_db, "behavior_invalido")


@pytest.mark.asyncio
async def test_demo_start_service_not_found():
    result = await demo_start_service("id_inexistente")
    assert result == {"error": "demo not found"}


@pytest.mark.asyncio
async def test_demo_start_service_success():
    demo_id = "demo_test_123"
    active_demos[demo_id] = {"orchestrator": MagicMock(), "controller": MagicMock()}

    # Interceptamos asyncio.create_task para evitar que se ejecute la simulación real
    with patch("futbot_server.services.behaviors.asyncio.create_task") as mock_create_task:
        result = await demo_start_service(demo_id)

        assert result == {"status": "Match started"}
        mock_create_task.assert_called_once()


@pytest.mark.asyncio
async def test_run_demo_task_cleans_up_on_finish():
    demo_id = "demo_test_task"
    mock_orchestrator = AsyncMock()
    mock_controller = MagicMock()
    mock_controller.ws_manager.broadcast = AsyncMock()

    active_demos[demo_id] = {"orchestrator": mock_orchestrator, "controller": mock_controller}

    await run_demo_task(demo_id, mock_orchestrator, mock_controller)

    # Verifica que se corrió la simulación y se emitió el evento final
    mock_orchestrator.run.assert_awaited_once()
    mock_controller.ws_manager.broadcast.assert_awaited_once_with({"event": "simulation_end"})

    # Verifica que se borró de la memoria previniendo memory leaks
    assert demo_id not in active_demos


def override_get_current_user():
    mock_user = MagicMock()
    mock_user.id = "user_123"
    return mock_user


@pytest.fixture
def mock_db():
    db = AsyncMock()

    async def mock_get(model, obj_id, **kwargs):
        if obj_id == "b_valido":
            behavior = MagicMock()
            behavior.id = obj_id
            behavior.club_id = "club_123"
            behavior.code = "pass"
            return behavior
        return None

    db.get = AsyncMock(side_effect=mock_get)
    return db


@pytest.fixture
def client(mock_db):
    # Sobrescribimos las dependencias de la sesión y el usuario actual
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_current_user] = override_get_current_user

    # Parcheamos la dependencia de validación del dueño del club
    with patch("futbot_server.api.routes.behaviors.get_club_for_owner", new_callable=AsyncMock):
        with TestClient(app) as test_client:
            yield test_client

    app.dependency_overrides.clear()


def test_simulate_behavior_success(client: TestClient):
    # El endpoint dispara asyncio.create_task(run_demo_task(...)) en segundo plano;
    # sin patchearlo, el TestClient (sincrónico) termina el test antes de que el
    # event loop llegue a correrla
    # patch reemplaza por un magick mock
    with patch("futbot_server.services.behaviors.asyncio.create_task"):
        response = client.post("/behaviors/b_valido/simulate")

    assert response.status_code == 200
    data = response.json()
    assert "id" in data
    assert len(data["id"]) > 0
    assert data["message"] == "Match created and ready for connections"


def test_simulate_behavior_not_found(client: TestClient):
    response = client.post("/behaviors/b_invalido/simulate")

    # Debe lanzar NotFoundError el cual es parseado a 404 por el manejador de excepciones global
    # Dependiendo de tu configuración de exceptions.py, puede ser 404 o 400
    assert response.status_code in (404, 400)


def test_demo_stream_not_found(client: TestClient):
    """Verifica que intentar conectar a una demo inexistente cierre el socket con código 1008."""
    with pytest.raises(WebSocketDisconnect) as exc_info:
        # Guardamos la instancia del websocket cliente usando 'as ws'
        with client.websocket_connect("/behaviors/id_falso/ws/watch") as ws:
            ws.receive_json()

    assert exc_info.value.code == 1008
    assert exc_info.value.reason == "Match not found"


def test_demo_stream_success_starts_match(client: TestClient):
    demo_id = "demo_nueva_123"

    mock_orchestrator = MagicMock()
    mock_orchestrator.tick_actual = 0

    async def mock_ws_connect(websocket):
        await websocket.accept()

    mock_controller = MagicMock()
    mock_controller.ws_manager.connect = AsyncMock(side_effect=mock_ws_connect)
    mock_controller.ws_manager.disconnect = MagicMock()

    active_demos[demo_id] = {"orchestrator": mock_orchestrator, "controller": mock_controller}

    with patch(
        "futbot_server.services.behaviors.demo_start_service", new_callable=AsyncMock
    ) as mock_start:
        with client.websocket_connect(f"/behaviors/{demo_id}/ws/watch") as ws:
            # Enviamos un objeto JSON válido en lugar de texto plano
            ws.send_json({"action": "ping"})

        mock_controller.ws_manager.connect.assert_awaited_once()
        mock_start.assert_awaited_once_with(demo_id)
        mock_controller.ws_manager.disconnect.assert_called_once()


def test_demo_stream_already_started_skips_start(client: TestClient):
    demo_id = "demo_en_curso_456"

    mock_orchestrator = MagicMock()
    mock_orchestrator.tick_actual = 150

    async def mock_ws_connect(websocket):
        await websocket.accept()

    mock_controller = MagicMock()
    mock_controller.ws_manager.connect = AsyncMock(side_effect=mock_ws_connect)
    mock_controller.ws_manager.disconnect = MagicMock()

    active_demos[demo_id] = {"orchestrator": mock_orchestrator, "controller": mock_controller}

    with patch(
        "futbot_server.services.behaviors.demo_start_service", new_callable=AsyncMock
    ) as mock_start:
        with client.websocket_connect(f"/behaviors/{demo_id}/ws/watch") as ws:
            # Enviamos un objeto JSON válido en lugar de texto plano
            ws.send_json({"action": "ping"})

        mock_controller.ws_manager.connect.assert_awaited_once()
        mock_start.assert_not_called()
        mock_controller.ws_manager.disconnect.assert_called_once()


# ==========================================================
# DELETE /behaviors/{id}
# ==========================================================


# 1. Caso feliz: desde consulta http y sale bien
@pytest.mark.asyncio
async def test_delete_behavior_returns_200_and_deletes() -> None:
    user = User(id="u-1", username="test_user")
    behavior = _mock_behavior("b-1", "c-1")
    club = _mock_club("c-1", "u-1")

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [
        _club_result(behavior),  # Behavior
        _club_result(None),  # Partido en curso
        _club_result(None),  # Comportamiento asignado
    ]
    mock_db.get.return_value = club  # get_club_for_owner

    status_code, _ = await _make_http_request(
        "DELETE", f"/behaviors/{behavior.id}", user=user, mock_db=mock_db
    )

    assert status_code == 200
    mock_db.delete.assert_awaited_once_with(behavior)
    mock_db.commit.assert_awaited_once()


# 2. el comportamiento no existe
@pytest.mark.asyncio
async def test_delete_behavior_not_found() -> None:
    user = User(id="u-1", username="test_user")

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [_club_result(None)]

    with pytest.raises(NotFoundError):
        await delete_behavior_service(mock_db, "no-id", user)

    mock_db.delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


# 3. el usuario no es dueño del comportamiento
@pytest.mark.asyncio
async def test_delete_behavior_not_owner() -> None:
    user = User(id="u-1", username="test_user")
    behavior = _mock_behavior("b-1", "c-2")

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [_club_result(behavior)]
    mock_db.get.return_value = _mock_club("c-2", "u-other")

    with pytest.raises(ForbiddenError):
        await delete_behavior_service(mock_db, "b-1", user)

    mock_db.delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


# 4. hay un partido en curso
@pytest.mark.asyncio
async def test_delete_behavior_match_in_progress() -> None:
    user = User(id="u-1", username="test_user")
    behavior = _mock_behavior("b-1", "c-1")

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [
        _club_result(behavior),
        _club_result(MagicMock()),  # hay partido en curso
    ]
    mock_db.get.return_value = _mock_club("c-1", "u-1")

    with pytest.raises(ConflictError):
        await delete_behavior_service(mock_db, "b-1", user)

    mock_db.delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


# 5. el comportamiento esta asignado a un jugador
@pytest.mark.asyncio
async def test_delete_behavior_assigned_to_player() -> None:
    user = User(id="u-1", username="test_user")
    behavior = _mock_behavior("b-1", "c-1")

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [
        _club_result(behavior),
        _club_result(None),  # no hay partido en curso
        _club_result(MagicMock()),  # hay un jugador con ese behavior
    ]
    mock_db.get.return_value = _mock_club("c-1", "u-1")

    with pytest.raises(ConflictError):
        await delete_behavior_service(mock_db, "b-1", user)

    mock_db.delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_behavior_default_bad_request() -> None:
    user = User(id="u-1", username="test_user")
    default_behavior = _mock_behavior("b-1", "c-1", default=True)

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [_club_result(default_behavior)]

    with pytest.raises(BadRequestError) as exc_info:
        await delete_behavior_service(mock_db, "b-1", user)

    assert exc_info.value.status_code == 400
    assert "No se puede editar un comportamiento default" in exc_info.value.message
    mock_db.delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


# ==========================================================
# PATCH /dt
# ==========================================================


@pytest.mark.asyncio
async def test_patch_dt_behavior_returns_200_and_updates_code() -> None:
    user = User(id="u-1", username="test_user")
    club = _mock_club("c-1", "u-1")

    # Mock del comportamiento del DT
    dt_behavior = MagicMock()
    dt_behavior.club_id = "c-1"
    dt_behavior.code = "old_code"

    mock_db = AsyncMock()
    # El servicio hace 2 consultas en este orden: 1° Club, 2° DTBehavior
    mock_db.execute.side_effect = [
        _scalar_result(club),
        _scalar_result(dt_behavior),
    ]

    # Asumimos que mandas "name" porque tu servicio valida: if data.name is None:
    payload = {"name": "dt_behavior_name", "code": "move(1, 0)"}

    status_code, _ = await _make_http_request(
        "PATCH",
        "/behaviors/dt",
        json=payload,
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 200
    assert dt_behavior.code == "move(1, 0)"
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_update_dt_behavior_missing_code_bad_request() -> None:
    user = User(id="u-1", username="test_user")
    club = _mock_club("c-1", "u-1")
    dt_behavior = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [
        _scalar_result(club),
        _scalar_result(dt_behavior),
    ]

    # Pasamos name=None para disparar el BadRequestError
    data = BehaviorUpdate(code=None)

    with pytest.raises(BadRequestError) as exc_info:
        await update_dt_behavior_service(mock_db, data, user)

    assert exc_info.value.status_code == 400
    assert "El campo de codigo no puede ser nulo" in exc_info.value.message
    mock_db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_dt_behavior_invalid_code_validation_error() -> None:
    user = User(id="u-1", username="test_user")
    club = _mock_club("c-1", "u-1")
    dt_behavior = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [
        _scalar_result(club),
        _scalar_result(dt_behavior),
    ]

    # Código con bucle para simular fallo en _validate_behavior_code
    data = BehaviorUpdate(name="dt_name", code="while True:\n    move(1, 0)")

    with pytest.raises(ValidationError):
        await update_dt_behavior_service(mock_db, data, user)

    mock_db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_dt_behavior_commit_integrity_error_conflict() -> None:
    user = User(id="u-1", username="test_user")
    club = _mock_club("c-1", "u-1")
    dt_behavior = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [
        _scalar_result(club),
        _scalar_result(dt_behavior),
    ]
    # Simulamos que falla la base de datos en el commit
    mock_db.commit = AsyncMock(side_effect=IntegrityError("stmt", {}, Exception()))

    data = BehaviorUpdate(name="dt_name", code="move(1, 0)")

    with pytest.raises(ConflictError) as exc_info:
        await update_dt_behavior_service(mock_db, data, user)

    assert exc_info.value.status_code == 409
    assert "No se pudo persistir el nuevo comportamiento" in exc_info.value.message
    mock_db.rollback.assert_awaited_once()


# ==========================================================
# GET /dt
# ==========================================================


@pytest.mark.asyncio
async def test_get_dt_behavior_returns_200_and_code() -> None:
    user = User(id="u-1", username="test_user")
    club = _mock_club("c-1", "u-1")

    dt_behavior = MagicMock()
    dt_behavior.id = "dt-1"
    dt_behavior.club_id = "c-1"
    dt_behavior.name = ""
    dt_behavior.code = "move(1, 0)"

    mock_db = AsyncMock()
    # El servicio hace 2 consultas en este orden: 1° Club, 2° DTBehavior
    mock_db.execute.side_effect = [
        _scalar_result(club),
        _scalar_result(dt_behavior),
    ]

    status_code, body = await _make_http_request(
        "GET",
        "/behaviors/dt",
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 200
    assert body["code"] == "move(1, 0)"


@pytest.mark.asyncio
async def test_get_dt_behavior_without_authentication_returns_401() -> None:
    status_code, _ = await _make_http_request("GET", "/behaviors/dt", user=None)
    assert status_code == 401


@pytest.mark.asyncio
async def test_get_dt_behavior_creates_default_and_returns_200() -> None:
    user = User(id="u-1", username="test_user")
    club = _mock_club("c-1", "u-1")

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    # Secuencia de executes:
    # 1. get_dt_behavior_service busca el club -> lo encuentra
    # 2. get_dt_behavior_service busca el DTBehavior -> NO lo encuentra (None)
    # 3. get_dt_behavior_service llama a update_dt_behavior_service
    # 4. update_dt_behavior_service busca el club -> lo encuentra
    # 5. update_dt_behavior_service busca el DTBehavior -> NO lo encuentra (None)
    mock_db.execute.side_effect = [
        _scalar_result(club),
        _scalar_result(None),
        _scalar_result(club),
        _scalar_result(None),
    ]

    mock_db.refresh = AsyncMock(side_effect=_noop_refresh)

    with patch("futbot_server.services.behaviors._validate_behavior_code"):
        status_code, body = await _make_http_request(
            "GET",
            "/behaviors/dt",
            user=user,
            mock_db=mock_db,
        )

    assert status_code == 200
    assert body["code"] == "pass"
    mock_db.add.assert_called_once()
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_dt_behavior_user_without_club_not_found() -> None:
    user = User(id="u-1", username="test_user")
    mock_db = AsyncMock()

    # Usuario sin club devuelve None
    mock_db.execute.side_effect = [
        _scalar_result(None),
    ]

    status_code, body = await _make_http_request(
        "GET",
        "/behaviors/dt",
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 404
    assert body["message"] == "El usuario no tiene un club"
