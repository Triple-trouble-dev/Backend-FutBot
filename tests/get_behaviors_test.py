from unittest.mock import AsyncMock, MagicMock

import pytest

from futbot_server.core.dependecies import get_club_from_user
from futbot_server.core.exceptions import NotFoundError
from futbot_server.schemas.behaviors import PaginatedBehaviorResponse
from futbot_server.services.behaviors import list_behaviors_service


# ---------------------------------------------------------------------------------
# get_club_from_user
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_from_user_success():
    club = MagicMock(id="club-1")
    user = MagicMock(club=club)

    result = await get_club_from_user(MagicMock(), user)

    assert result is club


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_from_user_no_club():
    user = MagicMock(club=None)

    with pytest.raises(NotFoundError):
        await get_club_from_user(MagicMock(), user)


# ---------------------------------------------------------------------------------
# list_behaviors_service
# ---------------------------------------------------------------------------------
def mock_db_for_behaviors(total_items: int, behaviors: list):

    mock_count_result = MagicMock()
    mock_count_result.scalar_one.return_value = total_items

    mock_items_result = MagicMock()
    mock_items_result.scalars.return_value.all.return_value = behaviors

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [mock_count_result, mock_items_result]
    return mock_db


@pytest.mark.asyncio
async def test_list_behaviors_success():
    club = MagicMock(id="club-1")
    user = MagicMock(club=club)

    behavior_1 = MagicMock(id="b1")
    behavior_1.name = "Defense 1"
    behavior_2 = MagicMock(id="b2")
    behavior_2.name = "Attack 1"

    mock_db = mock_db_for_behaviors(total_items=2, behaviors=[behavior_1, behavior_2])

    result = await list_behaviors_service(mock_db, user, page=1, page_size=10)

    assert isinstance(result, PaginatedBehaviorResponse)
    assert len(result.data) == 2
    assert result.data[0].id == "b1"
    assert result.data[1].id == "b2"
    assert result.meta.totalItems == 2
    assert result.meta.itemCount == 2
    assert result.meta.currentPage == 1
    assert result.meta.itemsPerPage == 10
    assert result.meta.totalPages == 1


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_club_not_found():
    user = MagicMock(club=None)

    with pytest.raises(NotFoundError):
        await list_behaviors_service(AsyncMock(), user)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_club_filter_always_applied():

    club = MagicMock(id="club-1")
    user = MagicMock(club=club)

    mock_db = mock_db_for_behaviors(total_items=0, behaviors=[])

    await list_behaviors_service(mock_db, user, page=1, page_size=10)

    count_query = mock_db.execute.call_args_list[0].args[0]
    items_query = mock_db.execute.call_args_list[1].args[0]

    assert "club_id" in str(count_query).lower()
    assert "club_id" in str(items_query).lower()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_applies_q_filter():
    club = MagicMock(id="club-1")
    user = MagicMock(club=club)

    mock_db = mock_db_for_behaviors(total_items=0, behaviors=[])

    await list_behaviors_service(mock_db, user, q="defen")

    items_query = mock_db.execute.call_args_list[1].args[0]
    assert "lower(behaviors.name)" in str(items_query).lower()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_no_q():
    club = MagicMock(id="club-1")
    user = MagicMock(club=club)

    mock_db = mock_db_for_behaviors(total_items=0, behaviors=[])

    await list_behaviors_service(mock_db, user, q=None)

    items_query = mock_db.execute.call_args_list[1].args[0]
    assert "lower(behaviors.name)" not in str(items_query).lower()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_empty_q():
    # q="" o solo espacios no debería aplicar el filtro (if q and q.strip()).
    club = MagicMock(id="club-1")
    user = MagicMock(club=club)

    mock_db = mock_db_for_behaviors(total_items=0, behaviors=[])

    await list_behaviors_service(mock_db, user, q="   ")

    items_query = mock_db.execute.call_args_list[1].args[0]
    assert "lower(behaviors.name)" not in str(items_query).lower()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_empty_result():
    club = MagicMock(id="club-1")
    user = MagicMock(club=club)

    mock_db = mock_db_for_behaviors(total_items=0, behaviors=[])

    result = await list_behaviors_service(mock_db, user)

    assert result.data == []
    assert result.meta.totalItems == 0
    assert result.meta.totalPages == 1


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_pagination_math():
    club = MagicMock(id="club-1")
    user = MagicMock(club=club)

    behavior = MagicMock(id="b1")
    behavior.name = "Defense 1"
    mock_db = mock_db_for_behaviors(total_items=11, behaviors=[behavior])

    result = await list_behaviors_service(mock_db, user, page=2, page_size=10)

    assert result.meta.totalPages == 2
    assert result.meta.currentPage == 2


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_list_behaviors_negative_paged():
    # page negativo o 0 no debería romper
    club = MagicMock(id="club-1")
    user = MagicMock(club=club)

    mock_db = mock_db_for_behaviors(total_items=0, behaviors=[])

    result = await list_behaviors_service(mock_db, user, page=-5, page_size=10)

    assert result.meta.currentPage == 1
