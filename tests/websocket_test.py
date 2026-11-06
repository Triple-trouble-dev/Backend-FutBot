from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import WebSocket, WebSocketDisconnect, status
from fastapi.websockets import WebSocketState

from futbot_server.api.routes.inbox import inbox_websocket
from futbot_server.core.exceptions import UnauthorizedError
from futbot_server.models import FriendlyInvite
from futbot_server.models.enums import FriendlyStatus
from futbot_server.models.user import User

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
