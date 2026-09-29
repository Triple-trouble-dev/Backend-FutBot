from unittest.mock import AsyncMock, MagicMock

import pytest

from futbot_server.core.exceptions import ConflictError
from futbot_server.schemas.auth import UserRegisterRequest
from futbot_server.services.auth import register_user


@pytest.mark.asyncio
async def test_register_user_success():
    # Arrange: simulamos una sesión de DB donde el username NO existe todavía
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    data = UserRegisterRequest(username="marti", password="Test1234")

    # Act
    token = await register_user(mock_db, data)

    # Assert
    assert isinstance(token, str)
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_register_user_duplicate_username():
    # Arrange: simulamos que el username YA existe
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    data = UserRegisterRequest(username="marti", password="Test1234")

    # Act & Assert
    with pytest.raises(ConflictError):
        await register_user(mock_db, data)

    mock_db.add.assert_not_called()
    mock_db.commit.assert_not_called()
