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
