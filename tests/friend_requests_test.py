from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError as PydanticValidationError

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.main import app
from futbot_server.models import FriendRequest, Friendship, User
from futbot_server.models.enums import RequestStatus
from futbot_server.schemas.friends import (
    FriendRequestDecision,
    FriendRequestResponse,
)

# helpers


def _make_mock_db(friend_request: FriendRequest | None = None) -> AsyncMock:
    mock_db = AsyncMock()
    added_items: list[Any] = []

    # db.add is synchronous in sqlalchemy
    mock_db.add = MagicMock(side_effect=lambda obj: added_items.append(obj))
    mock_db.added_items = added_items
    mock_db.get.return_value = friend_request

    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = result

    return mock_db


async def _make_http_patch(
    request_id: str,
    payload: dict[str, Any] | None = None,
    user: User | None = None,
    mock_db: AsyncMock | None = None,
) -> tuple[int, dict[str, Any]]:
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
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
            kwargs: dict[str, Any] = {}
            if payload is not None:
                kwargs["json"] = payload
            response = await client.patch(f"/friends/requests/{request_id}", **kwargs)
            return response.status_code, response.json()
    finally:
        app.dependency_overrides.clear()


# schema tests
class TestSchemasFriendRequests:
    def test_decision_schema_accepted_valid(self) -> None:
        # valid accepted status in decision schema
        data = FriendRequestDecision(status=RequestStatus.ACCEPTED)
        assert data.status == RequestStatus.ACCEPTED

    def test_decision_schema_rejected_valid(self) -> None:
        # valid rejected status in decision schema
        data = FriendRequestDecision(status=RequestStatus.REJECTED)
        assert data.status == RequestStatus.REJECTED

    def test_decision_schema_from_dict_accepted_valid(self) -> None:
        # valid deserialization with accepted status string
        data = FriendRequestDecision.model_validate({"status": "accepted"})
        assert data.status == RequestStatus.ACCEPTED

    def test_decision_schema_from_dict_rejected_valid(self) -> None:
        # valid deserialization with rejected status string
        data = FriendRequestDecision.model_validate({"status": "rejected"})
        assert data.status == RequestStatus.REJECTED

    def test_decision_schema_invalid_status_raises_validation_error(self) -> None:
        # invalid status value raises pydantic validation error
        with pytest.raises(PydanticValidationError):
            FriendRequestDecision.model_validate({"status": "pending"})

    def test_decision_schema_missing_status_raises_validation_error(self) -> None:
        # empty payload raises pydantic validation error
        with pytest.raises(PydanticValidationError):
            FriendRequestDecision.model_validate({})

    def test_response_schema_valid(self) -> None:
        # valid friend request response schema
        response = FriendRequestResponse(
            sender_id="user-sender",
            receiver_id="user-receiver",
            status=RequestStatus.ACCEPTED,
        )
        assert response.sender_id == "user-sender"
        assert response.receiver_id == "user-receiver"
        assert response.status == RequestStatus.ACCEPTED


# route tests
class TestRoutesFriendRequests:
    @pytest.mark.asyncio
    async def test_patch_friend_request_accept_success_200(self) -> None:
        # valid accept request updates friend request and creates friendship
        user = User(id="user-receiver", username="receiver_user")
        req = FriendRequest(
            id="req-10",
            sender_id="user-sender",
            receiver_id=user.id,
            status=RequestStatus.PENDING,
        )
        mock_db = _make_mock_db(friend_request=req)

        status_code, body = await _make_http_patch(
            request_id="req-10",
            payload={"status": "accepted"},
            user=user,
            mock_db=mock_db,
        )

        assert status_code == 200
        assert body["status"] == "accepted"
        assert body["sender_id"] == "user-sender"
        assert body["receiver_id"] == user.id

        # verifies friend request status was updated in database
        assert req.status == RequestStatus.ACCEPTED

        # verifies friendship relation was created in one direction
        assert len(mock_db.added_items) == 1
        friendship = mock_db.added_items[0]
        assert isinstance(friendship, Friendship)
        assert friendship.user_id == "user-sender"
        assert friendship.friend_id == user.id

        # verifies changes were committed
        mock_db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_patch_friend_request_reject_success_200(self) -> None:
        # valid reject request updates friend request without creating friendship
        user = User(id="user-receiver", username="receiver_user")
        req = FriendRequest(
            id="req-11",
            sender_id="user-sender",
            receiver_id=user.id,
            status=RequestStatus.PENDING,
        )
        mock_db = _make_mock_db(friend_request=req)

        status_code, body = await _make_http_patch(
            request_id="req-11",
            payload={"status": "rejected"},
            user=user,
            mock_db=mock_db,
        )

        assert status_code == 200
        assert body["status"] == "rejected"
        assert body["sender_id"] == "user-sender"
        assert body["receiver_id"] == user.id

        # verifies friend request status was updated to rejected
        assert req.status == RequestStatus.REJECTED

        # verifies no friendship relation was created
        assert len(mock_db.added_items) == 0

        # verifies changes were committed
        mock_db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_patch_friend_request_unauthorized_401(self) -> None:
        # unauthorized request without user token
        status_code, body = await _make_http_patch(
            request_id="req-1",
            payload={"status": "accepted"},
            user=None,
        )

        assert status_code == 401
        assert body.get("error") == "UNAUTHORIZED"

    @pytest.mark.asyncio
    async def test_patch_friend_request_not_receiver_third_party_403(self) -> None:
        # third party user cannot respond to request
        user = User(id="user-third-party", username="third_party_user")
        req = FriendRequest(
            id="req-12",
            sender_id="user-sender",
            receiver_id="real-receiver",
            status=RequestStatus.PENDING,
        )
        mock_db = _make_mock_db(friend_request=req)

        status_code, body = await _make_http_patch(
            request_id="req-12",
            payload={"status": "accepted"},
            user=user,
            mock_db=mock_db,
        )

        assert status_code == 403
        assert body.get("error") == "FORBIDDEN"

        # verifies friend request status was not modified
        assert req.status == RequestStatus.PENDING
        assert len(mock_db.added_items) == 0
        mock_db.commit.assert_not_called()

    @pytest.mark.asyncio
    async def test_patch_friend_request_sender_cannot_modify_403(self) -> None:
        # sender of the request cannot respond to it
        user = User(id="user-sender", username="sender_user")
        req = FriendRequest(
            id="req-13",
            sender_id=user.id,
            receiver_id="real-receiver",
            status=RequestStatus.PENDING,
        )
        mock_db = _make_mock_db(friend_request=req)

        status_code, body = await _make_http_patch(
            request_id="req-13",
            payload={"status": "accepted"},
            user=user,
            mock_db=mock_db,
        )

        assert status_code == 403
        assert body.get("error") == "FORBIDDEN"

        # verifies friend request status was not modified
        assert req.status == RequestStatus.PENDING
        assert len(mock_db.added_items) == 0
        mock_db.commit.assert_not_called()

    @pytest.mark.asyncio
    async def test_patch_friend_request_not_found_404(self) -> None:
        # non-existent friend request id
        user = User(id="user-receiver", username="receiver_user")
        mock_db = _make_mock_db(friend_request=None)

        status_code, body = await _make_http_patch(
            request_id="unknown-req-id",
            payload={"status": "accepted"},
            user=user,
            mock_db=mock_db,
        )

        assert status_code == 404
        assert body.get("error") == "NOT_FOUND"
        mock_db.commit.assert_not_called()

    @pytest.mark.asyncio
    async def test_patch_friend_request_invalid_status_value_422(self) -> None:
        # invalid status value sent in payload
        user = User(id="user-receiver", username="receiver_user")
        mock_db = _make_mock_db()

        status_code, body = await _make_http_patch(
            request_id="req-14",
            payload={"status": "pending"},
            user=user,
            mock_db=mock_db,
        )

        assert status_code == 422
        assert body.get("error") == "VALIDATION_ERROR"

    @pytest.mark.asyncio
    async def test_patch_friend_request_arbitrary_invalid_status_422(self) -> None:
        # arbitrary invalid status string sent in payload
        user = User(id="user-receiver", username="receiver_user")
        mock_db = _make_mock_db()

        status_code, body = await _make_http_patch(
            request_id="req-15",
            payload={"status": "approved"},
            user=user,
            mock_db=mock_db,
        )

        assert status_code == 422
        assert body.get("error") == "VALIDATION_ERROR"

    @pytest.mark.asyncio
    async def test_patch_friend_request_missing_status_field_422(self) -> None:
        # empty json payload missing required status
        user = User(id="user-receiver", username="receiver_user")
        mock_db = _make_mock_db()

        status_code, body = await _make_http_patch(
            request_id="req-16",
            payload={},
            user=user,
            mock_db=mock_db,
        )

        assert status_code == 422
        assert body.get("error") == "VALIDATION_ERROR"

    @pytest.mark.asyncio
    async def test_patch_friend_request_missing_body_422(self) -> None:
        # request without json body triggers validation error
        user = User(id="user-receiver", username="receiver_user")
        mock_db = _make_mock_db()

        status_code, body = await _make_http_patch(
            request_id="req-17",
            payload=None,
            user=user,
            mock_db=mock_db,
        )

        assert status_code == 422
        assert body.get("error") == "VALIDATION_ERROR"

    @pytest.mark.asyncio
    async def test_patch_friend_request_swagger_ui_available(self) -> None:
        # swagger ui documentation endpoint is accessible
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get("/docs")

        assert res.status_code == 200

    @pytest.mark.asyncio
    async def test_patch_friend_request_openapi_documentation(self) -> None:
        # openapi schema defines endpoint, parameters, description and return codes
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get("/openapi.json")

        assert res.status_code == 200
        openapi = res.json()
        paths = openapi.get("paths", {})
        assert "/friends/requests/{id}" in paths

        patch_spec = paths["/friends/requests/{id}"].get("patch", {})
        assert patch_spec is not None

        # parameters check (path param 'id')
        params = patch_spec.get("parameters", [])
        id_param = next(
            (p for p in params if p.get("name") == "id" and p.get("in") == "path"),
            None,
        )
        assert id_param is not None
        assert id_param.get("required") is True

        # request body schema check
        request_body = patch_spec.get("requestBody", {})
        assert request_body.get("required") is True
        content = request_body.get("content", {}).get("application/json", {})
        schema_ref = content.get("schema", {}).get("$ref", "")
        assert "FriendRequestDecision" in schema_ref

        # description / summary check
        assert "summary" in patch_spec or "description" in patch_spec

        # return status codes check
        responses = patch_spec.get("responses", {})
        assert "200" in responses
        assert "401" in responses
        assert "403" in responses
        assert "404" in responses
        assert "422" in responses
