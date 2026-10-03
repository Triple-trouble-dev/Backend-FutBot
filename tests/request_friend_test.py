from unittest.mock import AsyncMock, MagicMock

import pytest

from futbot_server.api.routes.friends import send_friend_request
from futbot_server.core.exceptions import BadRequestError, ConflictError, NotFoundError
from futbot_server.models import FriendRequest
from futbot_server.models.enums import RequestStatus
from futbot_server.schemas.friends import FriendRequestResponse, SendInvitationRequest
from futbot_server.services.friends import (
    exists_friendship_db,
    exists_request_db,
    generate_friend_request,
)


# ---------------------------------------------------------------------------------
# exists_friendship_db
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_exists_friendship_true():
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    assert await exists_friendship_db(mock_db, "u1", "u2") is True


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_exists_friendship_false():
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    assert await exists_friendship_db(mock_db, "u1", "u2") is False


# ---------------------------------------------------------------------------------
# exists_request_db
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_exists_request_true():
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    assert await exists_request_db(mock_db, "u1", "u2") is True


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_exists_request_filters_by_pending_status():
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    await exists_request_db(mock_db, "u1", "u2")

    query = mock_db.execute.call_args.args[0]
    assert "status" in str(query).lower()


# ---------------------------------------------------------------------------------
# generate_friend_request
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_generate_friend_request_to_self():
    mock_db = AsyncMock()
    mock_db.add = MagicMock()  # la hacemos sincronica porque python se queja

    with pytest.raises(BadRequestError):
        await generate_friend_request(mock_db, "u1", "u1")

    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_generate_friend_request_user_not_found():
    friendship_result = MagicMock()
    friendship_result.scalar_one_or_none.return_value = None

    request_result = MagicMock()
    request_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.return_value = None  # el usuario receptor no existe
    mock_db.execute.side_effect = [friendship_result, request_result]

    with pytest.raises(NotFoundError):
        await generate_friend_request(mock_db, "u2", "u1")

    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_generate_friend_request_already_friends():
    friendship_result = MagicMock()
    friendship_result.scalar_one_or_none.return_value = MagicMock()

    request_result = MagicMock()
    request_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.return_value = MagicMock(id="u2")
    mock_db.execute.side_effect = [friendship_result, request_result]

    with pytest.raises(ConflictError):
        await generate_friend_request(mock_db, "u2", "u1")

    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_generate_friend_request_already_pending():
    friendship_result = MagicMock()
    friendship_result.scalar_one_or_none.return_value = None

    request_result = MagicMock()
    request_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.return_value = MagicMock(id="u2")
    mock_db.execute.side_effect = [friendship_result, request_result]

    with pytest.raises(ConflictError):
        await generate_friend_request(mock_db, "u2", "u1")

    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_generate_friend_request_success():
    friendship_result = MagicMock()
    friendship_result.scalar_one_or_none.return_value = None

    request_result = MagicMock()
    request_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.return_value = MagicMock(id="u2")
    mock_db.execute.side_effect = [friendship_result, request_result]

    result = await generate_friend_request(mock_db, "u2", "u1")

    assert isinstance(result, FriendRequest)
    assert result.sender_id == "u1"
    assert result.receiver_id == "u2"
    assert result.status == RequestStatus.PENDING
    mock_db.add.assert_called_once_with(result)
    mock_db.commit.assert_awaited_once()
    mock_db.refresh.assert_awaited_once_with(result)


# ---------------------------------------------------------------------------------
# send_friend_request (endpoint)
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_send_friend_request_success():
    current_user = MagicMock(id="u1")
    body = SendInvitationRequest(user_id="u2")

    friendship_result = MagicMock()
    friendship_result.scalar_one_or_none.return_value = None

    request_result = MagicMock()
    request_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.return_value = MagicMock(id="u2")
    mock_db.execute.side_effect = [friendship_result, request_result]

    result = await send_friend_request(mock_db, body, current_user)

    assert isinstance(result, FriendRequestResponse)
    assert result.sender_id == "u1"
    assert result.receiver_id == "u2"
    assert result.status == RequestStatus.PENDING
    mock_db.commit.assert_awaited_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_send_friend_request_to_self():
    current_user = MagicMock(id="u1")
    body = SendInvitationRequest(user_id="u1")

    mock_db = AsyncMock()
    mock_db.add = MagicMock()

    with pytest.raises(BadRequestError):
        await send_friend_request(mock_db, body, current_user)

    mock_db.commit.assert_not_awaited()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_send_friend_request_user_not_found():
    current_user = MagicMock(id="u1")
    body = SendInvitationRequest(user_id="u2")

    friendship_result = MagicMock()
    friendship_result.scalar_one_or_none.return_value = None

    request_result = MagicMock()
    request_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.return_value = None
    mock_db.execute.side_effect = [friendship_result, request_result]

    with pytest.raises(NotFoundError):
        await send_friend_request(mock_db, body, current_user)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_send_friend_request_already_friends():
    current_user = MagicMock(id="u1")
    body = SendInvitationRequest(user_id="u2")

    friendship_result = MagicMock()
    friendship_result.scalar_one_or_none.return_value = MagicMock()

    request_result = MagicMock()
    request_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.return_value = MagicMock(id="u2")
    mock_db.execute.side_effect = [friendship_result, request_result]

    with pytest.raises(ConflictError):
        await send_friend_request(mock_db, body, current_user)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_send_friend_request_already_pending():
    current_user = MagicMock(id="u1")
    body = SendInvitationRequest(user_id="u2")

    friendship_result = MagicMock()
    friendship_result.scalar_one_or_none.return_value = None

    request_result = MagicMock()
    request_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.return_value = MagicMock(id="u2")
    mock_db.execute.side_effect = [friendship_result, request_result]

    with pytest.raises(ConflictError):
        await send_friend_request(mock_db, body, current_user)
