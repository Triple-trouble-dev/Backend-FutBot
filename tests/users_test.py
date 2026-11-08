import io
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest
from fastapi import UploadFile
from sqlalchemy.exc import IntegrityError

from futbot_server.api.routes.users import update_onboarding_endpoint
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)
from futbot_server.models import Club, User
from futbot_server.models.enums import OnboardingState
from futbot_server.schemas.users import OnboardingUpdateRequest
from futbot_server.services.users import edit_profile, update_onboarding
from tests.behaviors_test import _scalar_result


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


# ----------------
# Tests PATCH /users/me
# --------------

# --------------- Auxiliares -------------


# bd false, se hacen dos consultas:
# 1. Club del usuario (get_club_from_user)
# 2. Nombre ya en uso por otro usuario (None si esta libre)
def _make_db(club: Club, name_taken: str | None = None) -> AsyncMock:
    mock_db = AsyncMock()
    mock_db.execute.side_effect = [_scalar_result(club), _scalar_result(name_taken)]
    return mock_db


# Devuelve el tipo UploadFile para usar de avatar
def _make_avatar(content: bytes = b"imagen chica", content_type: str = "image/png") -> UploadFile:
    return UploadFile(
        filename="avatar.png", file=io.BytesIO(content), headers={"content-type": content_type}
    )


# --------- fin auxiliares --------------


# Ambos campos None
@pytest.mark.asyncio
async def test_edit_profile_without_fields_bad_request() -> None:
    user = User(id="u-1", username="viejo")
    mock_db = AsyncMock()

    with pytest.raises(BadRequestError) as exc_info:
        await edit_profile(mock_db, user, None, None)

    assert exc_info.value.status_code == 400
    mock_db.commit.assert_not_awaited()


# El nuevo nombre es el mismo que ya tiene el usuario
@pytest.mark.asyncio
async def test_edit_profile_same_username_conflict() -> None:
    user = User(id="u-1", username="viejo")
    club = Club(id="c-1", owner_id="u-1", name="Club1", avatar_url="http://viejo.png")
    mock_db = _make_db(club)

    with pytest.raises(ConflictError) as exc_info:
        await edit_profile(mock_db, user, "viejo", None)

    assert exc_info.value.status_code == 409
    mock_db.commit.assert_not_awaited()


# El nombre lo tiene otro usuario
@pytest.mark.asyncio
async def test_edit_profile_username_taken_conflict() -> None:
    user = User(id="u-1", username="viejo")
    club = Club(id="c-1", owner_id="u-1", name="Club1", avatar_url="http://viejo.png")
    mock_db = _make_db(club, name_taken="en-uso")

    with pytest.raises(ConflictError) as exc_info:
        await edit_profile(mock_db, user, "en-uso", None)

    assert exc_info.value.status_code == 409
    mock_db.commit.assert_not_awaited()


# Contenido del avatar invalido
@pytest.mark.asyncio
async def test_edit_profile_invalid_avatar_type_validation_error() -> None:
    user = User(id="u-1", username="viejo")
    club = Club(id="c-1", owner_id="u-1", name="Club1", avatar_url="http://viejo.png")
    mock_db = _make_db(club)

    with pytest.raises(ValidationError) as exc_info:
        await edit_profile(mock_db, user, None, _make_avatar(content_type="application/pdf"))

    assert exc_info.value.status_code == 422
    mock_db.commit.assert_not_awaited()


# Race condition: el commit falla por restriccion de la bd
@pytest.mark.asyncio
async def test_edit_profile_commit_integrity_error_conflict() -> None:
    user = User(id="u-1", username="viejo")
    club = Club(id="c-1", owner_id="u-1", name="Club1", avatar_url="http://viejo.png")
    mock_db = _make_db(club)
    mock_db.commit = AsyncMock(side_effect=IntegrityError("stmt", {}, Exception()))

    with pytest.raises(ConflictError) as exc_info:
        await edit_profile(mock_db, user, "nuevo", None)

    assert exc_info.value.status_code == 409
    mock_db.rollback.assert_awaited_once()
