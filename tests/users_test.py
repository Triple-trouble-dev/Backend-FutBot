from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest

from futbot_server.api.routes.users import update_onboarding_endpoint
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import NotFoundError, UnauthorizedError
from futbot_server.models.enums import OnboardingState
from futbot_server.schemas.users import OnboardingUpdateRequest
from futbot_server.services.users import update_onboarding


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


@pytest.mark.asyncio
@patch("futbot_server.api.routes.users.update_onboarding")
async def test_update_onboarding_endpoint_success(mock_update_onboarding):
    # Simulamos el body de la petición y el current user
    request_data = OnboardingUpdateRequest(status=OnboardingState.COMPLETED)

    mock_current_user = MagicMock()
    mock_current_user.id = "mocked-uuid-1234"

    mock_db = AsyncMock()

    # Simulamos que el servicio devuelve el usuario actualizado
    mock_updated_user = MagicMock()
    mock_updated_user.id = "mocked-uuid-1234"
    mock_update_onboarding.return_value = mock_updated_user

    # Ejecutamos el endpoint directamente
    response = await update_onboarding_endpoint(
        request=request_data, db=mock_db, current_user=mock_current_user
    )

    # Validaciones
    assert response == mock_updated_user
    mock_update_onboarding.assert_called_once_with(
        mock_db, "mocked-uuid-1234", OnboardingState.COMPLETED
    )


@pytest.mark.asyncio
@patch("futbot_server.api.routes.users.update_onboarding")
async def test_update_onboarding_endpoint_not_found(mock_update_onboarding):
    request_data = OnboardingUpdateRequest(status=OnboardingState.COMPLETED)

    mock_current_user = MagicMock()
    mock_current_user.id = "mocked-uuid-1234"

    mock_db = AsyncMock()

    # Simulamos que el servicio NO encuentra al usuario (retorna None)
    mock_update_onboarding.return_value = None

    # Validamos que se lance la excepción HTTP 404
    with pytest.raises(NotFoundError) as exc_info:
        await update_onboarding_endpoint(
            request=request_data, db=mock_db, current_user=mock_current_user
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.message == "Usuario no encontrado"
    mock_update_onboarding.assert_called_once()


@pytest.mark.asyncio
async def test_update_onboarding_success():
    # Simulamos la base de datos y un usuario existente
    mock_db = AsyncMock()
    mock_user = MagicMock()
    mock_user.id = "mocked-uuid-1234"
    # Estado inicial simulado
    mock_user.onboarding_status = OnboardingState.ACCOUNT

    mock_db.get.return_value = mock_user

    nuevo_estado = OnboardingState.COMPLETED

    # Ejecutamos el servicio
    result = await update_onboarding(db=mock_db, user_id="mocked-uuid-1234", status=nuevo_estado)

    # Validaciones
    assert result is not None
    assert result.id == "mocked-uuid-1234"
    assert result.onboarding_status == nuevo_estado

    mock_db.get.assert_called_once()
    mock_db.commit.assert_called_once()
    mock_db.refresh.assert_called_once_with(mock_user)


@pytest.mark.asyncio
async def test_update_onboarding_not_found():
    # Simulamos que la db no encuentra al usuario
    mock_db = AsyncMock()
    mock_db.get.return_value = None

    # Ejecutamos el servicio
    result = await update_onboarding(
        db=mock_db, user_id="ghost-uuid", status=OnboardingState.COMPLETED
    )

    # Validaciones
    assert result is None
    mock_db.get.assert_called_once()
    # Si no existe, no debe intentar guardar nada en DB
    mock_db.commit.assert_not_called()
    mock_db.refresh.assert_not_called()
