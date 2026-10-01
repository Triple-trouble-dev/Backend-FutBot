from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest

from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import UnauthorizedError
from futbot_server.services.users import search_users


def make_db(users, total_users=None):
    # DB falsa: scalars().all() devuelve users y scalar() devuelve total_users
    result = MagicMock()
    result.all.return_value = users

    mock_db = AsyncMock()
    mock_db.scalars.return_value = result
    mock_db.scalar.return_value = total_users
    return mock_db


# ---------------------------------------------------------------------------------
# search_users (service)
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_users_without_page_returns_all():
    # sin page -> no hay paginación, devuelve todo con totalPages = 1
    users = [MagicMock(id="u-1", username="juan"), MagicMock(id="u-2", username="juana")]
    mock_db = make_db(users)

    response = await search_users(mock_db, current_user_id="u-0", q="juan", page=None, page_size=10)

    assert [item.username for item in response.items] == ["juan", "juana"]
    assert response.total_pages == 1


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_users_no_matches_returns_empty_list():
    # ningún usuario coincide -> lista vacía y 0 páginas
    mock_db = make_db([])

    response = await search_users(mock_db, current_user_id="u-0", q="zzz", page=None, page_size=10)

    assert response.items == []
    assert response.total_pages == 0


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_users_with_page_calculates_total_pages():
    # 25 coincidencias con pageSize=10 -> 3 páginas (2 llenas + 1 parcial)
    users = [MagicMock(id=f"u-{i}", username=f"juan{i}") for i in range(10)]
    mock_db = make_db(users, total_users=25)

    response = await search_users(mock_db, current_user_id="u-0", q="juan", page=1, page_size=10)

    assert len(response.items) == 10
    assert response.total_pages == 3


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_users_with_page_and_no_matches():
    # con page y sin coincidencias -> count devuelve 0
    mock_db = make_db([], total_users=0)

    response = await search_users(mock_db, current_user_id="u-0", q="zzz", page=1, page_size=10)

    assert response.items == []
    assert response.total_pages == 0


# ---------------------------------------------------------------------------------
# get_current_user
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_user_invalid_token():
    # formato inválido de token jwt
    mock_db = AsyncMock()

    with pytest.raises(UnauthorizedError):
        await get_current_user(token="esto-no-es-un-jwt-valido", db=mock_db)

    mock_db.get.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_user_expired_token():
    # token válido pero vencido
    mock_db = AsyncMock()

    with (
        patch("futbot_server.core.security.jwt.decode", side_effect=jwt.ExpiredSignatureError),
        pytest.raises(UnauthorizedError),
    ):
        await get_current_user(token="cualquier-token", db=mock_db)

    mock_db.get.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_user_payload_without_sub():
    # el token decodifica bien, pero el payload no tiene "sub"
    mock_db = AsyncMock()

    with (
        patch(
            "futbot_server.core.dependencies.decode_access_token",
            return_value={
                "jti": "algun-id",
                "exp": 9999999999,
            },
        ),
        pytest.raises(UnauthorizedError),
    ):
        await get_current_user(token="token-valido-pero-incompleto", db=mock_db)

    mock_db.get.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_user_user_not_found():
    # el token es válido y trae un "sub", pero ese user_id no existe
    mock_db = AsyncMock()
    mock_db.get.return_value = None

    with (
        patch(
            "futbot_server.core.dependencies.decode_access_token",
            return_value={
                "sub": "user-inexistente",
                "jti": "algun-id",
            },
        ),
        pytest.raises(UnauthorizedError),
    ):
        await get_current_user(token="token-valido", db=mock_db)

    mock_db.get.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_user_valid_token():
    # el token es válido y el usuario existe
    mock_db = AsyncMock()

    user = MagicMock(
        id="user-123",
        username="juan",
    )

    mock_db.get.return_value = user

    with patch(
        "futbot_server.core.dependencies.decode_access_token",
        return_value={
            "sub": "user-123",
            "jti": "algun-id",
        },
    ):
        result = await get_current_user(token="token-valido", db=mock_db)

    assert result == user
    mock_db.get.assert_called_once()
