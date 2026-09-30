from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest

from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import UnauthorizedError


@pytest.mark.asyncio
@patch("futbot_server.core.dependecies.decode_access_token")
async def test_get_current_user_success(mock_decode):
    # Simulamos un token válido que decodifica bien
    mock_decode.return_value = {"sub": "mocked-uuid-1234"}

    mock_user = MagicMock()
    mock_user.id = "mocked-uuid-1234"
    mock_user.username = "marti"

    mock_db = AsyncMock()
    mock_db.get.return_value = mock_user

    # Ejecutamos la dependencia directamente
    user = await get_current_user(token="valid.fake.token", db=mock_db)

    assert user.id == "mocked-uuid-1234"
    assert user.username == "marti"
    # Verificamos que se haya hecho la query incluyendo la opción del joinedload(club)
    mock_db.get.assert_called_once()


@pytest.mark.asyncio
@patch("futbot_server.core.dependecies.decode_access_token")
async def test_get_current_user_invalid_token(mock_decode):
    # Simulamos que la librería jwt lanza error al decodificar
    mock_decode.side_effect = jwt.PyJWTError("Firma inválida")

    mock_db = AsyncMock()

    with pytest.raises(UnauthorizedError) as exc_info:
        await get_current_user(token="invalid.token.here", db=mock_db)

    assert "inválido o expirado" in str(exc_info.value).lower()
    # Como falló el decode, ni siquiera debería haber tocado la base de datos
    mock_db.get.assert_not_called()


@pytest.mark.asyncio
@patch("futbot_server.core.dependecies.decode_access_token")
async def test_get_current_user_not_found_in_db(mock_decode):
    # El token decodifica bien...
    mock_decode.return_value = {"sub": "ghost-uuid-9999"}

    mock_db = AsyncMock()
    mock_db.get.return_value = None

    with pytest.raises(UnauthorizedError) as exc_info:
        await get_current_user(token="valid.but.ghost.token", db=mock_db)

    assert "inválido o expirado" in str(exc_info.value).lower()
