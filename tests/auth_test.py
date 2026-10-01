from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from futbot_server.core.exceptions import ConflictError, UnauthorizedError
from futbot_server.schemas.auth import UserLoginRequest, UserRegisterRequest
from futbot_server.services.auth import login_user, register_user

# @pytest.mark.asyncio Le "avisa" a pytest que
# trabajamos con funcs asincronicas


#  ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_register_user_success():
    # Usuario no existente, aka None
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None

    # Objeto falso que representa la bbdd
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    data = UserRegisterRequest(username="marti", password="Test1234")

    # Prueba efectiva de register_user
    token = await register_user(mock_db, data)

    # Si anduvo todo bien -> token es un str
    assert isinstance(token, str)

    # Confirmación de que se realizó add y commit en la ejec.
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_register_user_duplicate_username():
    # Usuario existente
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    data = UserRegisterRequest(username="marti", password="Test1234")

    # With: "en este test quiero que si aparezca ConflictError (exito)"
    with pytest.raises(ConflictError) as exc_info:
        await register_user(mock_db, data)

    assert "El nombre de usuario ya está en uso" in str(exc_info.value)

    mock_db.add.assert_not_called()
    mock_db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
# Validacion Schema - no necesita async
def test_register__request_rejects_weak_password():
    with pytest.raises(ValidationError):
        UserRegisterRequest(username="marti", password="abcdefgh")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_register_user_username_is_case_sensitive():
    mock_result = MagicMock()
    # Simulamos que la query NO encuentra coincidencia para "Marti",
    # aunque en la base exista "marti" con minúscula.
    mock_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    data = UserRegisterRequest(username="Marti", password="Test1234")

    token = await register_user(mock_db, data)

    assert isinstance(token, str)
    mock_db.add.assert_called_once()

    # Verificamos que la query se armó comparando el username tal cual
    # Agregar -s al commnad p/ver el print por terminal
    called_query = mock_db.execute.call_args[0][0]
    print(called_query)
    print(str(called_query))
    assert "lower" not in str(called_query).lower()


@pytest.mark.asyncio
@patch("futbot_server.services.auth.verify_password")  # Asumiendo que tenés esta función en auth.py
async def test_login_user_success(mock_verify_password):
    # Simulamos que la contraseña coincide
    mock_verify_password.return_value = True

    # Creamos un mock del usuario que devuelve la DB
    mock_user = MagicMock()
    mock_user.id = "mocked-uuid-1234"
    mock_user.password_hash = "fake_hash"

    mock_db = AsyncMock()
    mock_db.scalar.return_value = mock_user

    data = UserLoginRequest(username="Marti", password="Test1234")

    token = await login_user(mock_db, data)

    assert isinstance(token, str)
    mock_verify_password.assert_called_once_with("Test1234", "fake_hash")


@pytest.mark.asyncio
async def test_login_user_not_found():
    mock_db = AsyncMock()
    # Simulamos que no existe el usuario
    mock_db.scalar.return_value = None

    data = UserLoginRequest(username="fantasmin", password="fantasmin123")

    with pytest.raises(UnauthorizedError) as exc_info:
        await login_user(mock_db, data)

    assert "incorrectos" in str(exc_info.value).lower()


@pytest.mark.asyncio
@patch("futbot_server.services.auth.verify_password")
async def test_login_user_wrong_password(mock_verify_password):
    # Simulamos que la contraseña es errónea
    mock_verify_password.return_value = False

    mock_user = MagicMock()
    mock_user.password_hash = "cualquiera"

    mock_db = AsyncMock()
    mock_db.scalar.return_value = mock_user

    data = UserLoginRequest(username="marti", password="cualquiera123")

    with pytest.raises(UnauthorizedError) as exc_info:
        await login_user(mock_db, data)

    assert "incorrectos" in str(exc_info.value).lower()
