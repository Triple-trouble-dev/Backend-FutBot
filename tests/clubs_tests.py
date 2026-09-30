from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from futbot_server.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from futbot_server.schemas.club import PlayerCreateRequest
from futbot_server.services.club import create_player


# ---------------------------------------------------------------------------------
# create_player (service)
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_player_success():
    club = MagicMock(id="club-1", owner_id="user-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.return_value = club

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = mock_result

    data = PlayerCreateRequest(
        name="Messi",
        number=10,
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
    )

    player = await create_player(mock_db, data, "club-1", user)

    assert player.club_id == "club-1"
    assert player.number == 10
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_player_club_not_found():
    # club no existe
    mock_db = AsyncMock()
    mock_db.get.return_value = None

    data = PlayerCreateRequest(
        name="Messi",
        number=10,
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
    )

    with pytest.raises(NotFoundError) as exc_info:
        await create_player(mock_db, data, "club-inexistente", MagicMock(id="user-1"))

    mock_db.add.assert_not_called()
    print("\n##### test_create_player_club_not_found #####")
    print(exc_info.value)
    print("\n############################################")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_player_user_is_not_owner():
    club = MagicMock(id="club-1", owner_id="otro-usuario")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.return_value = club

    data = PlayerCreateRequest(
        name="Messi",
        number=10,
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
    )

    with pytest.raises(ForbiddenError):
        await create_player(mock_db, data, "club-1", user)

    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_player_duplicate_number():
    # ya hay un jugador con ese número
    club = MagicMock(id="club-1", owner_id="user-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.return_value = club

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()
    mock_db.execute.return_value = mock_result

    data = PlayerCreateRequest(
        name="Messi",
        number=10,
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
    )

    with pytest.raises(ConflictError):
        await create_player(mock_db, data, "club-1", user)

    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------------
# PlayerCreateRequest (schema)
# ---------------------------------------------------------------------------------
def test_player_create_request_rejects_out_of_range_pacss():
    with pytest.raises(ValidationError) as exc_info:
        PlayerCreateRequest(
            name="Messi",
            number=10,
            power=150,
            agility=60,
            control=60,
            speed=60,
            strength=60,
        )
    print("\n##### test_player_create_request_rejects_out_of_range_pacss #####")
    print(exc_info.value)
    print("\n############################################")


def test_player_create_request_rejects_wrong_pacss_sum():
    with pytest.raises(ValidationError) as exc_info:
        PlayerCreateRequest(
            name="Messi",
            number=10,
            power=20,
            agility=20,
            control=20,
            speed=20,
            strength=20,
        )
    print("\n##### test_player_create_request_rejects_wrong_pacss_sum #####")
    print(exc_info.value)
    print("\n############################################")
