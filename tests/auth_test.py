from unittest.mock import AsyncMock, MagicMock

import pytest

from futbot_server.core.exceptions import ConflictError
from futbot_server.schemas.auth import UserRegisterRequest
from futbot_server.services.auth import confirm_registration, register_user

# @pytest.mark.asyncio Le "avisa" a pytest que
# trabajamos con funcs asincronicas


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_register_user_success():
    # Usuario no existente
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    # Nuevos mocks para redis y background_tasks
    mock_redis = AsyncMock()
    mock_bg_tasks = MagicMock()

    data = UserRegisterRequest(username="marti", email="marti@example.com", password="Test1234")

    # Ahora register_user devuelve un dict (ej: {"message": "Código enviado..."})
    response = await register_user(mock_db, data, mock_redis, mock_bg_tasks)

    # Validamos que responda un diccionario y que se haya encolado la tarea del email
    assert isinstance(response, dict)
    mock_bg_tasks.add_task.assert_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_register_user_duplicate_username():
    # Creamos el mock del usuario y le asignamos el username conflictivo
    mock_user = MagicMock()
    mock_user.username = "marti"

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_user

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    mock_redis = AsyncMock()
    mock_bg_tasks = MagicMock()

    data = UserRegisterRequest(username="marti", email="marti@example.com", password="Test1234")

    with pytest.raises(ConflictError) as exc_info:
        await register_user(mock_db, data, mock_redis, mock_bg_tasks)

    assert "El nombre de usuario ya está en uso" in str(exc_info.value)
    mock_bg_tasks.add_task.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_register_user_username_is_case_sensitive():
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    mock_redis = AsyncMock()
    mock_bg_tasks = MagicMock()

    data = UserRegisterRequest(username="Marti", email="marti@example.com", password="Test1234")

    response = await register_user(mock_db, data, mock_redis, mock_bg_tasks)

    assert isinstance(response, dict)

    called_query = mock_db.execute.call_args[0][0]
    assert "lower" not in str(called_query).lower()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_confirm_registration_success():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()

    # Simulamos que Redis encuentra el código correcto guardado
    mock_redis.get.return_value = "123456"

    # Si tu lógica dentro de confirm_registration busca al usuario para actualizarlo:
    mock_user = MagicMock()
    mock_db.scalar.return_value = mock_user

    # Ejecutamos la confirmación
    token = await confirm_registration(mock_db, mock_redis, "user-123", "123456")

    # Confirmamos que este paso sí devuelve el JWT final
    assert isinstance(token, str)
    mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_register_user_duplicate_email():
    # Creamos el mock del usuario con un username distinto pero el mismo email
    mock_user = MagicMock()
    mock_user.username = "otro_usuario"
    mock_user.email = "marti@example.com"

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_user

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    mock_redis = AsyncMock()
    mock_bg_tasks = MagicMock()

    data = UserRegisterRequest(username="marti", email="marti@example.com", password="Test1234")

    with pytest.raises(ConflictError) as exc_info:
        await register_user(mock_db, data, mock_redis, mock_bg_tasks)

    assert "El email ya está en uso" in str(exc_info.value)

    # La tarea de enviar el mail no debe llamarse si hay conflicto
    mock_bg_tasks.add_task.assert_not_called()
