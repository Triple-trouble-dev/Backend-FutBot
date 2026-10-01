from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError as PydanticValidationError

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.main import app
from futbot_server.models.behavior import Behavior
from futbot_server.models.user import User
from futbot_server.schemas.behaviors import (
    BehaviorResponseItem,
    PaginatedBehaviorResponse,
    PaginationMeta,
)
from futbot_server.services.behaviors import list_behaviors_service

# Helpers


def _make_mock_db(total_items: int, behaviors: list[Behavior]) -> AsyncMock:
    mock_db = AsyncMock()

    # sequential execute returns: 1st call for total count, 2nd call for items
    count_result = MagicMock()
    count_result.scalar_one.return_value = total_items

    items_result = MagicMock()
    items_result.scalars.return_value.all.return_value = behaviors

    mock_db.execute.side_effect = [count_result, items_result]
    return mock_db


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
            response = await client.get("/behaviors", params=params)
            return response.status_code, response.json()
    finally:
        app.dependency_overrides.clear()


# Schema tests


# ---------------------------------------------------------------------------------
def test_behavior_response_item_valid() -> None:
    item = BehaviorResponseItem(id="b-1", name="behavior_1", type="defensive")
    assert item.id == "b-1"
    assert item.name == "behavior_1"
    assert item.type == "defensive"


# ---------------------------------------------------------------------------------
def test_behavior_response_item_optional_type() -> None:
    item = BehaviorResponseItem(id="b-2", name="behavior_2")
    assert item.id == "b-2"
    assert item.name == "behavior_2"
    assert item.type is None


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
    data = [BehaviorResponseItem(id="b-1", name="behavior_1", type="custom")]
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


# Service tests


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_service_empty() -> None:
    mock_db = _make_mock_db(total_items=0, behaviors=[])
    result = await list_behaviors_service(db=mock_db, page=1, page_size=10)

    assert result.data == []
    assert result.meta.totalItems == 0
    assert result.meta.itemCount == 0
    assert result.meta.totalPages == 0
    assert result.meta.currentPage == 1


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_service_pagination_meta() -> None:
    sample_behaviors = [
        Behavior(id=f"b-{i}", club_id="c-1", name=f"behavior_{i}", code="pass") for i in range(1, 4)
    ]
    mock_db = _make_mock_db(total_items=25, behaviors=sample_behaviors)

    result = await list_behaviors_service(db=mock_db, page=1, page_size=10)

    assert result.meta.totalItems == 25
    assert result.meta.itemCount == 3
    assert result.meta.totalPages == 3
    assert result.meta.itemsPerPage == 10
    assert result.meta.currentPage == 1


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_service_with_name_filter() -> None:
    filtered_behavior = Behavior(id="b-1", club_id="c-1", name="behavior_alpha", code="pass")
    mock_db = _make_mock_db(total_items=1, behaviors=[filtered_behavior])

    result = await list_behaviors_service(db=mock_db, page=1, page_size=10, q="alpha")

    assert result.meta.totalItems == 1
    assert len(result.data) == 1
    assert result.data[0].name == "behavior_alpha"


# HTTP Route tests (GET /behaviors)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_behaviors_route_unauthorized_401() -> None:
    status_code, body = await _make_http_get(user=None)
    assert status_code == 401
    assert body.get("error") == "UNAUTHORIZED"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_behaviors_route_success_200() -> None:
    user = User(id="u-1", username="test_user")
    sample_behaviors = [
        Behavior(id=f"b-{i}", club_id="c-1", name=f"behavior_{i}", code="pass") for i in range(1, 3)
    ]
    mock_db = _make_mock_db(total_items=2, behaviors=sample_behaviors)

    status_code, body = await _make_http_get(user=user, mock_db=mock_db)

    assert status_code == 200
    assert "data" in body
    assert "meta" in body
    assert body["meta"]["totalItems"] == 2
    assert len(body["data"]) == 2
    assert body["data"][0]["name"] == "behavior_1"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_behaviors_route_with_query_filter_200() -> None:
    user = User(id="u-1", username="test_user")
    matched = Behavior(id="b-1", club_id="c-1", name="behavior_alpha", code="pass")
    mock_db = _make_mock_db(total_items=1, behaviors=[matched])

    status_code, body = await _make_http_get(
        params={"q": "alpha"},
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 200
    assert body["meta"]["totalItems"] == 1
    assert body["data"][0]["name"] == "behavior_alpha"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_behaviors_route_pagination_camelcase_param_200() -> None:
    user = User(id="u-1", username="test_user")
    mock_db = _make_mock_db(total_items=10, behaviors=[])

    status_code, body = await _make_http_get(
        params={"page": 2, "pageSize": 5},
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 200
    assert body["meta"]["currentPage"] == 2
    assert body["meta"]["itemsPerPage"] == 5


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_behaviors_route_pagination_snake_case_param_200() -> None:
    # snake_case page_size query param alias supported alongside camelcase pageSize
    user = User(id="u-1", username="test_user")
    mock_db = _make_mock_db(total_items=10, behaviors=[])

    status_code, body = await _make_http_get(
        params={"page": 1, "page_size": 5},
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 200
    assert body["meta"]["itemsPerPage"] == 5


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_param", ["page=0", "pageSize=0", "pageSize=101"])
async def test_get_behaviors_route_validation_error_422(invalid_param: str) -> None:
    user = User(id="u-1", username="test_user")
    mock_db = AsyncMock()

    key, value = invalid_param.split("=")
    status_code, body = await _make_http_get(
        params={key: int(value)},
        user=user,
        mock_db=mock_db,
    )

    assert status_code == 422
    assert body.get("error") == "VALIDATION_ERROR"


# ==========================================================

# Helpers Simples para Tests de Rutas
# ==========================================================


async def _noop_refresh(obj):
    # 1. Simulamos que la DB le asigna un ID primario
    if not getattr(obj, "id", None):
        obj.id = "mock-behavior-id"

    # 2. Simulamos la propagación de llaves foráneas de SQLAlchemy
    if getattr(obj, "club", None):
        obj.club_id = obj.club.id


def _mock_behavior(behavior_id: str, club_id: str) -> MagicMock:
    behavior = MagicMock()
    behavior.id = behavior_id
    behavior.club_id = club_id
    behavior.name = "behavior_alpha"
    behavior.code = "return ATTACK"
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


# ==========================================================
# POST /behaviors
# ==========================================================


@pytest.mark.asyncio
async def test_create_behavior_returns_201_and_associates_behavior_with_authenticated_user() -> (
    None
):
    user = User(id="u-1", username="test_user")
    user.club = _mock_club("c-1", "u-1")

    mock_db = AsyncMock()
    # El servicio create_behavior busca 1 vez el Club
    mock_db.get.return_value = _mock_club("c-1", "u-1")

    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock(side_effect=_noop_refresh)

    payload = {"name": "behavior_alpha", "code": "return ATTACK"}

    status_code, body = await _make_http_request(
        "POST", "/behaviors", json=payload, user=user, mock_db=mock_db
    )

    assert status_code == 201
    assert body["name"] == payload["name"]


@pytest.mark.asyncio
async def test_create_behavior_without_authentication_returns_401() -> None:
    status_code, _ = await _make_http_request(
        "POST", "/behaviors", json={"name": "test", "code": "return ATTACK"}, user=None
    )
    assert status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{}, {"name": "only_name"}, {"code": "return ONLY_CODE"}])
async def test_create_behavior_with_incomplete_payload_returns_422(payload: dict[str, Any]) -> None:
    user = User(id="u-1", username="test_user")
    status_code, _ = await _make_http_request(
        "POST", "/behaviors", json=payload, user=user, mock_db=AsyncMock()
    )
    assert status_code == 422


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
