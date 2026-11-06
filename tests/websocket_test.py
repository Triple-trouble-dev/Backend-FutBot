from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import WebSocket, WebSocketDisconnect, status
from fastapi.websockets import WebSocketState

from futbot_server.api.routes.inbox import inbox_websocket
from futbot_server.core.exceptions import NotFoundError, UnauthorizedError
from futbot_server.models import FriendlyInvite
from futbot_server.models.enums import FriendlyStatus
from futbot_server.models.user import User
from futbot_server.schemas.inbox import InboxItemType
from futbot_server.services.inbox import mark_match_as_finished_service

# --- MOCKS PARA INBOX Y WEBSOCKETS ---


def _make_invite(
    invite_id: str,
    sender_id: str,
    opponent_id: str,
    time: datetime,
    status: FriendlyStatus = FriendlyStatus.PENDING,
    match_id: str | None = None,
) -> FriendlyInvite:
    return FriendlyInvite(
        id=invite_id,
        sender_id=sender_id,
        opponent_id=opponent_id,
        status=status,
        match_id=match_id,
        created_at=time,
    )


def _make_inbox_ws_mock_db(invite: FriendlyInvite | None = None) -> AsyncMock:
    mock_db = AsyncMock()

    result = MagicMock()
    result.scalar_one_or_none.return_value = invite

    mock_db.execute.return_value = result

    # Para el commit
    mock_db.commit = AsyncMock()

    return mock_db


# --- TESTS DE NOTIFICACIONES WEBSOCKET ---


class TestWebsocketNotifications:
    @pytest.mark.asyncio
    @patch("futbot_server.services.inbox.ws_manager.send_personal_message", new_callable=AsyncMock)
    async def test_mark_match_as_finished_sends_websocket_notifications(
        self, mock_send_ws: AsyncMock
    ) -> None:
        # Simulamos que la invitacion existe
        invite = _make_invite(
            invite_id="inv-123",
            sender_id="user-a",
            opponent_id="user-b",
            time=datetime.now(UTC),
            match_id="match-xyz",
        )
        db_mock = _make_inbox_ws_mock_db(invite=invite)

        await mark_match_as_finished_service(db_mock, "match-xyz")

        expected_payload = {
            "event": "INBOX_UPDATE",
            "data": {
                "id": "inv-123",
                "type": InboxItemType.FRIENDLY_INVITE.value,
                "match_id": "match-xyz",
                "status": FriendlyStatus.FINISHED.value,
            },
        }

        # Debe llamarse 2 veces, una para cada involucrado
        assert mock_send_ws.call_count == 2
        mock_send_ws.assert_any_call("user-a", expected_payload)
        mock_send_ws.assert_any_call("user-b", expected_payload)

    @pytest.mark.asyncio
    @patch("futbot_server.services.inbox.ws_manager.send_personal_message", new_callable=AsyncMock)
    async def test_mark_match_as_finished_not_found_raises_error(
        self, mock_send_ws: AsyncMock
    ) -> None:
        # Si la invitacion no existe, tira error y no manda websockets
        db_mock = _make_inbox_ws_mock_db(invite=None)

        with pytest.raises(NotFoundError):
            await mark_match_as_finished_service(db_mock, "match-xyz")

        assert mock_send_ws.call_count == 0

    @pytest.mark.asyncio
    @patch("futbot_server.services.inbox.ws_manager.send_personal_message", new_callable=AsyncMock)
    async def test_mark_match_as_finished_handles_disconnected_users(
        self, mock_send_ws: AsyncMock
    ) -> None:
        # Simulamos que la invitacion existe
        invite = _make_invite(
            invite_id="inv-123",
            sender_id="user-a",
            opponent_id="user-b",
            time=datetime.now(UTC),
            match_id="match-xyz",
        )
        db_mock = _make_inbox_ws_mock_db(invite=invite)

        # Simulamos que la implementacion de websocket maneja silenciosamente
        # a los usuarios desconectados (solo se llama a la funcion, si falla de
        # otra forma deberia cachearse en el manager). Aqui mockeamos retorno normal.
        mock_send_ws.return_value = None

        await mark_match_as_finished_service(db_mock, "match-xyz")

        # La llamada se realiza igual sin errores en la ejecucion del servicio
        assert mock_send_ws.call_count == 2

    @pytest.mark.asyncio
    @patch("futbot_server.api.routes.inbox.ws_manager", new_callable=AsyncMock)
    @patch("futbot_server.api.routes.inbox.get_current_user")
    async def test_websocket_successful_authentication(
        self, mock_get_user: AsyncMock, mock_ws_manager: AsyncMock
    ) -> None:
        # Arrange
        user = User(id="user-123", username="testuser")
        mock_get_user.return_value = user

        mock_ws = AsyncMock(spec=WebSocket)
        mock_ws.receive_json.return_value = {"action": "authenticate", "token": "valid.jwt.token"}
        mock_ws.receive_text.side_effect = WebSocketDisconnect()
        mock_db = AsyncMock()

        # Act
        await inbox_websocket(websocket=mock_ws, db=mock_db)

        # Assert
        mock_ws.accept.assert_awaited_once()
        mock_get_user.assert_awaited_once_with(token="valid.jwt.token", db=mock_db)

        mock_ws_manager.connect.assert_awaited_once_with(mock_ws, "user-123")
        # Ensure disconnect is asserted properly based on whether it is async in your implementation
        mock_ws_manager.disconnect.assert_called_once_with(mock_ws, "user-123")

    @pytest.mark.asyncio
    async def test_websocket_missing_token_or_action_closes_connection(self) -> None:
        # Arrange
        mock_ws = AsyncMock(spec=WebSocket)
        # Payload inválido: sin token o con acción incorrecta
        mock_ws.receive_json.return_value = {"action": "other", "some_data": 123}
        mock_db = AsyncMock()

        # Act
        await inbox_websocket(websocket=mock_ws, db=mock_db)

        # Assert
        mock_ws.accept.assert_awaited_once()
        mock_ws.close.assert_awaited_once_with(
            code=status.WS_1008_POLICY_VIOLATION, reason="Falta token o acción de autenticación"
        )

    @pytest.mark.asyncio
    @patch("futbot_server.api.routes.inbox.get_current_user")
    async def test_websocket_invalid_token_closes_connection(
        self, mock_get_user: AsyncMock
    ) -> None:
        # Arrange
        # Simulamos que la validación del token falla
        mock_get_user.side_effect = UnauthorizedError(message="Token inválido")

        mock_ws = AsyncMock(spec=WebSocket)
        mock_ws.receive_json.return_value = {"action": "authenticate", "token": "bad.jwt.token"}
        mock_db = AsyncMock()

        # Act
        await inbox_websocket(websocket=mock_ws, db=mock_db)

        # Assert
        mock_ws.accept.assert_awaited_once()
        mock_ws.close.assert_awaited_once_with(
            code=status.WS_1008_POLICY_VIOLATION, reason="Token inválido o expirado"
        )

    @pytest.mark.asyncio
    async def test_websocket_invalid_json_format_closes_connection(self) -> None:
        # Arrange
        mock_ws = AsyncMock(spec=WebSocket)
        # Simulamos que enviar texto plano (o un JSON roto) lanza una excepción al parsear
        mock_ws.receive_json.side_effect = ValueError("JSON Decode Error")
        mock_ws.client_state = WebSocketState.CONNECTED
        mock_db = AsyncMock()

        # Act
        await inbox_websocket(websocket=mock_ws, db=mock_db)

        # Assert
        mock_ws.accept.assert_awaited_once()
        mock_ws.close.assert_awaited_once_with(
            code=status.WS_1008_POLICY_VIOLATION, reason="Formato de mensaje inválido"
        )
