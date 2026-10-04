import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError as PydanticValidationError

from futbot_server.core.database import get_db_session
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from futbot_server.main import app
from futbot_server.models.club import Club
from futbot_server.models.enums import FriendlyStatus
from futbot_server.models.player import Player
from futbot_server.models.social import FriendlyInvite
from futbot_server.models.user import User
from futbot_server.schemas.friendlies import (
    FriendlyCreateRequest,
    FriendlyStarter,
    LineupInput,
    LineupStarterInput,
    ResolveFriendlyRequest,
)
from futbot_server.services.friendlies import (
    create_friendly_service,
    get_club,
    get_friendly_invite,
    resolve_friendly,
    validate_lineup,
)

# Helpers


def _make_valid_payload(opponent_id: str = "opp-1") -> dict[str, Any]:
    return {
        "opponent_id": opponent_id,
        "lineup": {
            "formation": "1-1-1",
            "starters": [
                {"id": "p1", "order": 1},
                {"id": "p2", "order": 2},
                {"id": "p3", "order": 3},
            ],
            "substitutes": ["p4", "p5", "p6"],
        },
    }


def _make_valid_request(opponent_id: str = "opp-1") -> FriendlyCreateRequest:
    return FriendlyCreateRequest.model_validate(_make_valid_payload(opponent_id))


def _make_mock_db(
    opponent: User | None = None,
    user_club: Club | None = None,
    opponent_club: Club | None = None,
    existing_invite: FriendlyInvite | None = None,
    players: list[Player] | None = None,
) -> AsyncMock:
    mock_db = AsyncMock()
    added_items: list[Any] = []

    # db.add is synchronous in sqlalchemy; magicmock avoids unawaited coroutine warnings
    mock_db.add = MagicMock(side_effect=lambda obj: added_items.append(obj))

    # fake flush and refresh use uuid for ids
    async def fake_flush() -> None:
        for item in added_items:
            if getattr(item, "id", None) is None:
                item.id = str(uuid.uuid4())

    async def fake_refresh(obj: Any) -> None:
        if getattr(obj, "id", None) is None:
            obj.id = str(uuid.uuid4())
        if getattr(obj, "created_at", None) is None:
            obj.created_at = datetime.now(UTC)

    mock_db.flush.side_effect = fake_flush
    mock_db.refresh.side_effect = fake_refresh
    mock_db.get.return_value = opponent

    # sequential db.execute responses:
    # 1. user_club, 2. opponent_club, 3. existing_invite, 4. players
    def make_result(
        scalar_val: object = None, scalars_list: list[object] | None = None
    ) -> MagicMock:
        res = MagicMock()
        res.scalar_one_or_none.return_value = scalar_val
        res.scalars.return_value.all.return_value = scalars_list or []
        return res

    mock_db.execute.side_effect = [
        make_result(scalar_val=user_club),
        make_result(scalar_val=opponent_club),
        make_result(scalar_val=existing_invite),
        make_result(scalars_list=players),
    ]

    return mock_db


async def _make_http_post(
    payload: dict[str, Any],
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
            response = await client.post("/friendlies", json=payload)
            return response.status_code, response.json()
    finally:
        app.dependency_overrides.clear()


# Service layer tests


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_success() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")
    players = [
        Player(
            id=f"p{i}",
            club_id=user_club.id,
            name=f"Jugador {i}",
            number=i,
            is_active=True,
            behavior_id=f"beh-{i}",
        )
        for i in range(1, 7)
    ]

    db = _make_mock_db(
        opponent=opponent,
        user_club=user_club,
        opponent_club=opp_club,
        existing_invite=None,
        players=players,
    )
    request_data = _make_valid_request(opponent_id=opponent.id)

    response = await create_friendly_service(db=db, data=request_data, user=user)

    assert response.sender_id == user.id
    assert response.opponent_id == opponent.id
    assert response.status == FriendlyStatus.PENDING
    assert response.id is not None
    assert response.sender_lineup_id is not None
    assert isinstance(response.created_at, datetime)

    # 8 items added: 1 lineup + 3 starters + 3 substitutes + 1 friendly invite
    assert db.add.call_count == 8
    db.commit.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_self_invite_fails() -> None:
    user = User(id="user-1", username="sender")
    db = AsyncMock()
    request_data = _make_valid_request(opponent_id=user.id)

    with pytest.raises(BadRequestError) as exc_info:
        await create_friendly_service(db=db, data=request_data, user=user)

    assert "El usuario no puede invitarse a si mismo" in str(exc_info.value)
    db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_opponent_not_found() -> None:
    user = User(id="user-1", username="sender")
    db = _make_mock_db(opponent=None)
    request_data = _make_valid_request(opponent_id="inexistente")

    with pytest.raises(NotFoundError) as exc_info:
        await create_friendly_service(db=db, data=request_data, user=user)

    assert "El oponente no existe" in str(exc_info.value)
    db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_sender_without_club() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    db = _make_mock_db(opponent=opponent, user_club=None)
    request_data = _make_valid_request(opponent_id=opponent.id)

    with pytest.raises(NotFoundError) as exc_info:
        await create_friendly_service(db=db, data=request_data, user=user)

    assert "El usuario no tiene club" in str(exc_info.value)
    db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_opponent_without_club() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    db = _make_mock_db(opponent=opponent, user_club=user_club, opponent_club=None)
    request_data = _make_valid_request(opponent_id=opponent.id)

    with pytest.raises(NotFoundError) as exc_info:
        await create_friendly_service(db=db, data=request_data, user=user)

    assert "El oponente no tiene un club" in str(exc_info.value)
    db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_already_pending_invite_conflict() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")
    existing_invite = MagicMock()
    db = _make_mock_db(
        opponent=opponent,
        user_club=user_club,
        opponent_club=opp_club,
        existing_invite=existing_invite,
    )
    request_data = _make_valid_request(opponent_id=opponent.id)

    with pytest.raises(ConflictError) as exc_info:
        await create_friendly_service(db=db, data=request_data, user=user)

    assert "Ya existe un amistoso pendiente" in str(exc_info.value)
    db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_invalid_lineup_counts() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")
    db = _make_mock_db(opponent=opponent, user_club=user_club, opponent_club=opp_club)

    # payload with only 2 starters instead of 3
    payload = _make_valid_payload(opponent.id)
    payload["lineup"]["starters"] = [{"id": "p1", "order": 1}, {"id": "p2", "order": 2}]
    request_data = FriendlyCreateRequest.model_validate(payload)

    with pytest.raises(ValidationError) as exc_info:
        await create_friendly_service(db=db, data=request_data, user=user)

    assert "exactamente 3 titulares y 3 suplentes" in str(exc_info.value)
    db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_invalid_starter_orders() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")
    db = _make_mock_db(opponent=opponent, user_club=user_club, opponent_club=opp_club)

    # repeated order numbers [1, 2, 2]
    payload = _make_valid_payload(opponent.id)
    payload["lineup"]["starters"][2]["order"] = 2
    request_data = FriendlyCreateRequest.model_validate(payload)

    with pytest.raises(ValidationError) as exc_info:
        await create_friendly_service(db=db, data=request_data, user=user)

    assert "El orden de los titulares debe ser 1, 2 y 3" in str(exc_info.value)
    db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_duplicate_players_in_lineup() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")
    db = _make_mock_db(opponent=opponent, user_club=user_club, opponent_club=opp_club)

    # p1 repeated across starters and substitutes
    payload = _make_valid_payload(opponent.id)
    payload["lineup"]["substitutes"][0] = "p1"
    request_data = FriendlyCreateRequest.model_validate(payload)

    with pytest.raises(ValidationError) as exc_info:
        await create_friendly_service(db=db, data=request_data, user=user)

    assert "Los jugadores no pueden repetirse en la alineación" in str(exc_info.value)
    db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_inactive_or_foreign_player() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")

    # query returns only 5 matching players instead of 6
    players = [
        Player(
            id=f"p{i}",
            club_id=user_club.id,
            name=f"Jugador {i}",
            number=i,
            is_active=True,
            behavior_id=f"beh-{i}",
        )
        for i in range(1, 6)
    ]
    db = _make_mock_db(
        opponent=opponent,
        user_club=user_club,
        opponent_club=opp_club,
        existing_invite=None,
        players=players,
    )
    request_data = _make_valid_request(opponent_id=opponent.id)

    with pytest.raises(ValidationError) as exc_info:
        await create_friendly_service(db=db, data=request_data, user=user)

    assert "no pertenecen a tu club o están inactivos" in str(exc_info.value)
    db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_friendly_player_without_behavior() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")

    # p3 is missing a behavior script
    players = [
        Player(
            id=f"p{i}",
            club_id=user_club.id,
            name=f"Jugador {i}",
            number=i,
            is_active=True,
            behavior_id=f"beh-{i}" if i != 3 else None,
        )
        for i in range(1, 7)
    ]
    db = _make_mock_db(
        opponent=opponent,
        user_club=user_club,
        opponent_club=opp_club,
        existing_invite=None,
        players=players,
    )
    request_data = _make_valid_request(opponent_id=opponent.id)

    with pytest.raises(ValidationError) as exc_info:
        await create_friendly_service(db=db, data=request_data, user=user)

    assert "no tiene un comportamiento asignado" in str(exc_info.value)
    db.commit.assert_not_called()


# Schema validation tests


# ---------------------------------------------------------------------------------
def test_friendly_starter_order_range_validation() -> None:
    # order boundary checks (ge=1, le=3)
    with pytest.raises(PydanticValidationError):
        FriendlyStarter(id="p1", order=0)

    with pytest.raises(PydanticValidationError):
        FriendlyStarter(id="p1", order=4)


# HTTP Route tests (POST /friendlies) with status codes


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_unauthorized_401() -> None:
    status_code, body = await _make_http_post(payload={}, user=None)

    assert status_code == 401
    assert body.get("error") == "UNAUTHORIZED"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_self_invite_fails_400() -> None:
    user = User(id="user-1", username="sender")
    mock_db = AsyncMock()
    payload = _make_valid_payload(opponent_id=user.id)

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 400
    assert body.get("error") == "BAD_REQUEST"
    assert "El usuario no puede invitarse a si mismo" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_opponent_not_found_404() -> None:
    user = User(id="user-1", username="sender")
    mock_db = _make_mock_db(opponent=None)
    payload = _make_valid_payload(opponent_id="inexistente")

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 404
    assert body.get("error") == "NOT_FOUND"
    assert "El oponente no existe" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_sender_without_club_404() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    mock_db = _make_mock_db(opponent=opponent, user_club=None)
    payload = _make_valid_payload(opponent_id=opponent.id)

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 404
    assert body.get("error") == "NOT_FOUND"
    assert "El usuario no tiene club" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_opponent_without_club_404() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    mock_db = _make_mock_db(opponent=opponent, user_club=user_club, opponent_club=None)
    payload = _make_valid_payload(opponent_id=opponent.id)

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 404
    assert body.get("error") == "NOT_FOUND"
    assert "El oponente no tiene un club" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_pending_invite_conflict_409() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")
    existing_invite = MagicMock()
    mock_db = _make_mock_db(
        opponent=opponent,
        user_club=user_club,
        opponent_club=opp_club,
        existing_invite=existing_invite,
    )
    payload = _make_valid_payload(opponent_id=opponent.id)

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 409
    assert body.get("error") == "CONFLICT"
    assert "Ya existe un amistoso pendiente con este usuario" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_validation_error_missing_body_422() -> None:
    user = User(id="user-1", username="sender")
    mock_db = AsyncMock()

    # empty payload triggers schema validation before service call
    status_code, body = await _make_http_post(payload={}, user=user, mock_db=mock_db)

    assert status_code == 422
    assert body.get("error") == "VALIDATION_ERROR"
    assert "opponent_id" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_invalid_lineup_counts_422() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")
    mock_db = _make_mock_db(opponent=opponent, user_club=user_club, opponent_club=opp_club)

    payload = _make_valid_payload(opponent.id)
    payload["lineup"]["starters"] = [{"id": "p1", "order": 1}, {"id": "p2", "order": 2}]

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 422
    assert body.get("error") == "VALIDATION_ERROR"
    assert "exactamente 3 titulares y 3 suplentes" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_invalid_starter_orders_422() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")
    mock_db = _make_mock_db(opponent=opponent, user_club=user_club, opponent_club=opp_club)

    payload = _make_valid_payload(opponent.id)
    payload["lineup"]["starters"][2]["order"] = 2

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 422
    assert body.get("error") == "VALIDATION_ERROR"
    assert "El orden de los titulares debe ser 1, 2 y 3" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_duplicate_players_422() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")
    mock_db = _make_mock_db(opponent=opponent, user_club=user_club, opponent_club=opp_club)

    payload = _make_valid_payload(opponent.id)
    payload["lineup"]["substitutes"][0] = "p1"

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 422
    assert body.get("error") == "VALIDATION_ERROR"
    assert "Los jugadores no pueden repetirse en la alineación" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_inactive_or_foreign_player_422() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")

    players = [
        Player(
            id=f"p{i}",
            club_id=user_club.id,
            name=f"Jugador {i}",
            number=i,
            is_active=True,
            behavior_id=f"beh-{i}",
        )
        for i in range(1, 6)
    ]
    mock_db = _make_mock_db(
        opponent=opponent,
        user_club=user_club,
        opponent_club=opp_club,
        existing_invite=None,
        players=players,
    )
    payload = _make_valid_payload(opponent.id)

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 422
    assert body.get("error") == "VALIDATION_ERROR"
    assert "no pertenecen a tu club o están inactivos" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_player_without_behavior_422() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")

    players = [
        Player(
            id=f"p{i}",
            club_id=user_club.id,
            name=f"Jugador {i}",
            number=i,
            is_active=True,
            behavior_id=f"beh-{i}" if i != 3 else None,
        )
        for i in range(1, 7)
    ]
    mock_db = _make_mock_db(
        opponent=opponent,
        user_club=user_club,
        opponent_club=opp_club,
        existing_invite=None,
        players=players,
    )
    payload = _make_valid_payload(opponent_id=opponent.id)

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 422
    assert body.get("error") == "VALIDATION_ERROR"
    assert "no tiene un comportamiento asignado" in body.get("message", "")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_route_create_friendly_success_201() -> None:
    user = User(id="user-1", username="sender")
    opponent = User(id="user-2", username="receiver")
    user_club = Club(id="club-1", owner_id=user.id, name="Club Sender")
    opp_club = Club(id="club-2", owner_id=opponent.id, name="Club Opponent")

    players = [
        Player(
            id=f"p{i}",
            club_id=user_club.id,
            name=f"Jugador {i}",
            number=i,
            is_active=True,
            behavior_id=f"beh-{i}",
        )
        for i in range(1, 7)
    ]
    mock_db = _make_mock_db(
        opponent=opponent,
        user_club=user_club,
        opponent_club=opp_club,
        existing_invite=None,
        players=players,
    )
    payload = _make_valid_payload(opponent_id=opponent.id)

    status_code, body = await _make_http_post(payload=payload, user=user, mock_db=mock_db)

    assert status_code == 201
    assert body["sender_id"] == user.id
    assert body["opponent_id"] == opponent.id
    assert body["status"] == "pending"
    assert "id" in body
    assert "sender_lineup_id" in body
    assert "created_at" in body


# -------------------------------------------
# aceptar-rechazar amistoso -----------------
# -------------------------------------------


def test_request_accepted_with_lineup_ok():
    lineup = LineupInput(
        formation="1-1-1",
        starters=[LineupStarterInput(id="p1", order=1)],
        substitutes=["p2"],
    )

    data = ResolveFriendlyRequest(status="accepted", lineup=lineup)

    assert data.status == "accepted"
    assert data.lineup is lineup


def test_request_invalid_status_fails():
    with pytest.raises(PydanticValidationError):
        ResolveFriendlyRequest(status="pending")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_friendly_invite_not_found():
    user = MagicMock(id="u2")

    mock_db = AsyncMock()
    mock_db.get.return_value = None

    with pytest.raises(NotFoundError):
        await get_friendly_invite(mock_db, "inv-1", user)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_friendly_invite_user_not_opponent():
    user = MagicMock(id="otro-usuario-no-oponente")
    invite = MagicMock(opponent_id="desafiado", status=FriendlyStatus.PENDING)

    mock_db = AsyncMock()
    mock_db.get.return_value = invite

    with pytest.raises(ForbiddenError):
        await get_friendly_invite(mock_db, "inv-1", user)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_friendly_invite_resolved():
    user = MagicMock(id="desafiado")
    invite = MagicMock(opponent_id="desafiado", status=FriendlyStatus.REJECTED)

    mock_db = AsyncMock()
    mock_db.get.return_value = invite

    with pytest.raises(ConflictError):
        await get_friendly_invite(mock_db, "inv-1", user)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_friendly_invite_success():
    user = MagicMock(id="desafiado")
    invite = MagicMock(opponent_id="desafiado", status=FriendlyStatus.PENDING)

    mock_db = AsyncMock()
    mock_db.get.return_value = invite

    result = await get_friendly_invite(mock_db, "inv-1", user)

    assert result is invite


# ---------------------------------------------------------------------------------
# get_club
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_success():
    club = MagicMock(id="club-1")

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = club

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    result = await get_club(mock_db, "desafiado")

    assert result is club


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_not_found():
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    with pytest.raises(NotFoundError):
        await get_club(mock_db, "desafiado")


# ---------------------------------------------------------------------------------
# validate_lineup
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_validate_lineup_no_starters():
    club = MagicMock(id="club-1")
    lineup = LineupInput(formation="1-1-1", starters=[], substitutes=["p2"])

    mock_db = AsyncMock()

    with pytest.raises(ValidationError):
        await validate_lineup(mock_db, lineup, club)

    mock_db.execute.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_validate_lineup_duplicated_players():
    # p1 es titular y también suplente
    club = MagicMock(id="club-1")
    lineup = LineupInput(
        formation="1-1-1",
        starters=[LineupStarterInput(id="p1", order=1)],
        substitutes=["p1"],
    )

    mock_db = AsyncMock()

    with pytest.raises(ValidationError):
        await validate_lineup(mock_db, lineup, club)

    mock_db.execute.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_validate_lineup_some_players_not_exist():
    club = MagicMock(id="club-1")
    lineup = LineupInput(
        formation="1-1-1",
        starters=[LineupStarterInput(id="p1", order=1)],
        substitutes=["p2"],
    )

    # la base devuelve solo 1 de los 2 jugadores pedidos
    player_1 = MagicMock(id="p1", club_id="club-1", behavior_id="b1")

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [player_1]

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    with pytest.raises(ValidationError):
        await validate_lineup(mock_db, lineup, club)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_validate_lineup_player_from_another_club():
    club = MagicMock(id="club-1")
    lineup = LineupInput(
        formation="1-1-1",
        starters=[LineupStarterInput(id="p1", order=1)],
        substitutes=["p2"],
    )

    player_1 = MagicMock(id="p1", club_id="club-1", behavior_id="b1")
    player_2 = MagicMock(id="p2", club_id="club-2", behavior_id="b2")  # otro club

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [player_1, player_2]

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    with pytest.raises(ValidationError):
        await validate_lineup(mock_db, lineup, club)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_validate_lineup_player_without_behavior():
    club = MagicMock(id="club-1")
    lineup = LineupInput(
        formation="1-1-1",
        starters=[LineupStarterInput(id="p1", order=1)],
        substitutes=["p2"],
    )

    player_1 = MagicMock(id="p1", club_id="club-1", behavior_id="b1")
    player_2 = MagicMock(id="p2", club_id="club-1", behavior_id=None)

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [player_1, player_2]

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    with pytest.raises(ValidationError):
        await validate_lineup(mock_db, lineup, club)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_validate_lineup_success():
    club = MagicMock(id="club-1")
    lineup = LineupInput(
        formation="1-1-1",
        starters=[
            LineupStarterInput(id="p1", order=1),
            LineupStarterInput(id="p2", order=2),
        ],
        substitutes=["p3"],
    )

    player_1 = MagicMock(id="p1", club_id="club-1", behavior_id="b1")
    player_2 = MagicMock(id="p2", club_id="club-1", behavior_id="b2")
    player_3 = MagicMock(id="p3", club_id="club-1", behavior_id="b3")

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [player_1, player_2, player_3]

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    result = await validate_lineup(mock_db, lineup, club)

    assert result is None


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_invite_not_found():
    current_user = MagicMock(id="u2")
    data = ResolveFriendlyRequest(status="rejected")

    mock_db = AsyncMock()
    mock_db.get.return_value = None

    with pytest.raises(NotFoundError):
        await resolve_friendly(mock_db, "inv-1", data, current_user)

    mock_db.commit.assert_not_awaited()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_friendly_accepted():
    current_user = MagicMock(id="u2")
    lineup = LineupInput(
        formation="1-1-1",
        starters=[LineupStarterInput(id="p1", order=1)],
        substitutes=["p2"],
    )
    data = ResolveFriendlyRequest(status="accepted", lineup=lineup)
    invite = MagicMock(id="inv-1", sender_id="u1", opponent_id="u2", status=FriendlyStatus.PENDING)

    club_result = MagicMock()
    club_result.scalar_one_or_none.return_value = MagicMock(id="club-1")

    player_1 = MagicMock(id="p1", club_id="club-1", behavior_id="b1")
    player_2 = MagicMock(id="p2", club_id="club-1", behavior_id="b2")
    players_result = MagicMock()
    players_result.scalars.return_value.all.return_value = [player_1, player_2]

    mock_db = AsyncMock()
    mock_db.get.return_value = invite

    mock_db.execute.side_effect = [club_result, players_result]

    result = await resolve_friendly(mock_db, "inv-1", data, current_user)

    assert result.id == "inv-1"
    assert result.status == "accepted"
    assert result.sender_id == "u1"
    assert result.opponent_id == "u2"
    assert invite.status == FriendlyStatus.ACCEPTED
    mock_db.commit.assert_awaited_once()
    mock_db.refresh.assert_awaited_once_with(invite)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_friendly_accepted_user_without_club():
    current_user = MagicMock(id="u2")
    lineup = LineupInput(
        formation="1-1-1",
        starters=[LineupStarterInput(id="p1", order=1)],
        substitutes=[],
    )
    data = ResolveFriendlyRequest(status="accepted", lineup=lineup)
    invite = MagicMock(id="inv-1", sender_id="u1", opponent_id="u2", status=FriendlyStatus.PENDING)

    club_result = MagicMock()
    club_result.scalar_one_or_none.return_value = None  # no tiene club

    mock_db = AsyncMock()
    mock_db.get.return_value = invite
    mock_db.execute.side_effect = [club_result]

    with pytest.raises(NotFoundError):
        await resolve_friendly(mock_db, "inv-1", data, current_user)

    assert invite.status == FriendlyStatus.PENDING
    mock_db.commit.assert_not_awaited()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_friendly_rejected():
    current_user = MagicMock(id="u2")
    data = ResolveFriendlyRequest(status="rejected")
    invite = MagicMock(id="inv-1", sender_id="u1", opponent_id="u2", status=FriendlyStatus.PENDING)

    mock_db = AsyncMock()
    mock_db.get.return_value = invite

    result = await resolve_friendly(mock_db, "inv-1", data, current_user)

    assert result.id == "inv-1"
    assert result.status == "rejected"
    assert result.sender_id == "u1"
    assert result.opponent_id == "u2"
    assert invite.status == FriendlyStatus.REJECTED
    mock_db.commit.assert_awaited_once()
    mock_db.refresh.assert_awaited_once_with(invite)
    # al rechazar no se busca club ni jugadores
    mock_db.execute.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resolve_friendly_accepted_invalid_lineup():
    current_user = MagicMock(id="u2")
    lineup = LineupInput(
        formation="1-1-1",
        starters=[LineupStarterInput(id="p1", order=1)],
        substitutes=["p2"],
    )
    data = ResolveFriendlyRequest(status="accepted", lineup=lineup)
    invite = MagicMock(id="inv-1", sender_id="u1", opponent_id="u2", status=FriendlyStatus.PENDING)

    club_result = MagicMock()
    club_result.scalar_one_or_none.return_value = MagicMock(id="club-1")

    # la base devuelve solo 1 de los 2 jugadores -> lineup inválida
    player_1 = MagicMock(id="p1", club_id="club-1", behavior_id="b1")
    players_result = MagicMock()
    players_result.scalars.return_value.all.return_value = [player_1]

    mock_db = AsyncMock()
    mock_db.get.return_value = invite
    mock_db.execute.side_effect = [club_result, players_result]

    with pytest.raises(ValidationError):
        await resolve_friendly(mock_db, "inv-1", data, current_user)

    assert invite.status == FriendlyStatus.PENDING
    mock_db.commit.assert_not_awaited()
