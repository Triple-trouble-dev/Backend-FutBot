from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from futbot_server.core.exceptions import NotFoundError
from futbot_server.models import FriendlyInvite
from futbot_server.models.enums import FriendlyStatus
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
