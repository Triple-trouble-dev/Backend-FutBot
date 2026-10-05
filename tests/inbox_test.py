from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import BadRequestError
from futbot_server.main import app
from futbot_server.models import FriendlyInvite, FriendRequest, User
from futbot_server.models.enums import FriendlyStatus, RequestStatus
from futbot_server.schemas.inbox import InboxItemType
from futbot_server.services.inbox import list_inbox_service

# HELPERS


def _make_invite(
    invite_id: str,
    sender_id: str,
    opponent_id: str,
    time: datetime,
    status: FriendlyStatus = FriendlyStatus.PENDING,
) -> FriendlyInvite:
    return FriendlyInvite(
        id=invite_id,
        sender_id=sender_id,
        opponent_id=opponent_id,
        status=status,
        match_id=None,
        created_at=time,
    )


def _make_friend_request(
    request_id: str,
    sender_id: str,
    receiver_id: str,
    time: datetime,
    status: RequestStatus = RequestStatus.PENDING,
) -> FriendRequest:
    return FriendRequest(
        id=request_id,
        sender_id=sender_id,
        receiver_id=receiver_id,
        status=status,
        created_at=time,
    )


def _make_users(*user_ids: str) -> list[User]:
    return [User(id=user_id, username=f"name-{user_id}") for user_id in user_ids]


# Hace un mock para cada consulta
def _make_result(rows: list[Any]) -> MagicMock:
    result = MagicMock()
    result.scalars.return_value.all.return_value = rows
    return result


# Base de datos falsa
# debe poder contestar consultas de FriendlyInvite, de FriendRequest y de User
def _make_inbox_mock_db(
    invites: list[FriendlyInvite] | None = None,
    request: list[FriendRequest] | None = None,
    users: list[User] | None = None,
) -> AsyncMock:
    mock_db = AsyncMock()
    mock_db.execute.side_effect = [
        # Tiene tres elementos, se devuelve uno por llamada
        _make_result(invites or []),
        _make_result(request or []),
        _make_result(users or []),
    ]
    return mock_db


# Hace un GET /inbox reemplazando el usuario y la base de datos por falsos
async def _make_http_get(
    params: dict[str, Any] | None = None,
    user: User | None = None,
    mock_db: AsyncMock | None = None,
) -> tuple[int, dict[str, Any]]:
    if user is not None:

        def _override_user() -> User:
            return user

        app.dependency_overrides[get_current_user] = _override_user
    else:
        app.dependency_overrides.pop(get_current_user, None)

    if mock_db is not None:

        async def _override_db() -> AsyncGenerator[AsyncMock, None]:
            yield mock_db

        app.dependency_overrides[get_db_session] = _override_db
    else:
        app.dependency_overrides.pop(get_db_session, None)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/inbox", params=params)
            return response.status_code, response.json()
    finally:
        app.dependency_overrides.clear()


# TESTS


# 1-Paginas invalidas
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "page, page_size, expected_message",
    [
        (0, None, "page debe ser mayor o igual a 1"),
        (5, -5, "pageSize debe ser mayor o igual a 1"),
        (1, 0, "pageSize debe ser mayor o igual a 1"),
    ],
)
async def test_list_inbox_invalid_pages(
    page: int,
    page_size: int,
    expected_message: str,
) -> None:
    user = User(id="1", username="juan")
    db = AsyncMock()

    with pytest.raises(BadRequestError) as exc_info:
        await list_inbox_service(db=db, user=user, page=page, pageSize=page_size)

    assert expected_message in str(exc_info.value)
    db.execute.assert_not_called()


# 2-Inbox devuelve items == [] y total_pages == 0
@pytest.mark.asyncio
async def test_list_inbox_empty_returns_empty_list() -> None:
    user = User(id="404", username="juan")
    db = _make_inbox_mock_db()

    response = await list_inbox_service(db=db, user=user, pageSize=10)

    assert response.items == []
    assert response.total_pages == 1


# 3-Flujo completo, controlo que devuelva
# sender, recipient y el tipo (partido o solicitud de amistad)
@pytest.mark.asyncio
async def test_list_inbox_returns_sender_recipient_and_type() -> None:
    user = User(id="u1", username="yo")
    invite = _make_invite(
        "1", sender_id="u1", opponent_id="u2", time=datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    )
    request = _make_friend_request(
        "2", sender_id="u3", receiver_id="u1", time=datetime(2026, 1, 1, 12, 5, tzinfo=UTC)
    )
    db = _make_inbox_mock_db(
        invites=[invite],
        request=[request],
        users=_make_users("u1", "u2", "u3"),
    )

    response = await list_inbox_service(db=db, user=user, pageSize=5)

    assert len(response.items) == 2
    by_id = {item.id: item for item in response.items}

    assert by_id["1"].type == InboxItemType.FRIENDLY_INVITE
    assert by_id["1"].sender.id == "u1"
    assert by_id["1"].sender.username == "name-u1"
    assert by_id["1"].recipient.id == "u2"
    assert by_id["1"].recipient.username == "name-u2"

    assert by_id["2"].type == InboxItemType.FRIEND_REQUEST
    assert by_id["2"].sender.id == "u3"
    assert by_id["2"].sender.username == "name-u3"
    assert by_id["2"].recipient.id == "u1"
    assert by_id["2"].recipient.username == "name-u1"


# Reviso que el orden sea correcto
@pytest.mark.asyncio
async def test_list_inbox_order() -> None:
    user = User(id="i1", username="yo")
    invites = [
        _make_invite("i1", "u1", "u2", time=datetime(2026, 1, 1, 12, 30, tzinfo=UTC)),
        _make_invite("i2", "u3", "u1", time=datetime(2026, 1, 3, 18, 45, tzinfo=UTC)),
    ]
    requests = [
        _make_friend_request("r1", "u4", "u1", time=datetime(2026, 1, 2, 9, 0, tzinfo=UTC)),
        _make_friend_request("r2", "u1", "u5", time=datetime(2026, 1, 1, 12, 0, tzinfo=UTC)),
    ]
    db = _make_inbox_mock_db(
        invites=invites, request=requests, users=_make_users("u1", "u2", "u3", "u4", "u5")
    )

    response = await list_inbox_service(db=db, user=user)

    assert [item.id for item in response.items] == ["i2", "r1", "i1", "r2"]


# Los amistosos finalizados tambien se devuelven
@pytest.mark.asyncio
async def test_list_inbox_includes_finished_invites() -> None:
    user = User(id="u1", username="yo")
    invite = _make_invite(
        "1",
        sender_id="u1",
        opponent_id="u2",
        time=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
        status=FriendlyStatus.FINISHED,
    )
    db = _make_inbox_mock_db(invites=[invite], users=_make_users("u1", "u2"))

    response = await list_inbox_service(db=db, user=user)

    assert response.items[0].status == FriendlyStatus.FINISHED


# Cubre la ruta, el filtro por status y la paginacion
@pytest.mark.asyncio
async def test_route_list_inbox_with_status_and_page_200() -> None:
    user = User(id="u1", username="yo")
    invite = _make_invite(
        "1", sender_id="u1", opponent_id="u2", time=datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    )
    request = _make_friend_request(
        "2", sender_id="u3", receiver_id="u1", time=datetime(2026, 1, 1, 12, 5, tzinfo=UTC)
    )
    mock_db = _make_inbox_mock_db(
        invites=[invite],
        request=[request],
        users=_make_users("u1", "u2", "u3"),
    )

    status_code, body = await _make_http_get(
        params={"status": "pending", "page": 1, "pageSize": 1}, user=user, mock_db=mock_db
    )

    assert status_code == 200
    # hay 2 notificaciones pero pageSize=1: solo viene la mas reciente
    assert [item["id"] for item in body["items"]] == ["2"]
