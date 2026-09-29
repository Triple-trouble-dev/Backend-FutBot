from unittest.mock import AsyncMock, MagicMock

import pytest

from futbot_server.core.exceptions import ForbiddenError, NotFoundError
from futbot_server.models.club import Club, Player
from futbot_server.services.players import get_player_for_owner, update_behavior


# ---------------------------------------------------------------------------------
# get_player_for_owner
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_player_for_owner_success():
    player = MagicMock(club_id="club-1")
    club = MagicMock(owner_id="user-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, club]  # 1° get -> jugador, 2° get -> club

    result = await get_player_for_owner(mock_db, "player-1", user)

    assert result is player
    mock_db.get.assert_any_call(Player, "player-1")
    mock_db.get.assert_any_call(Club, "club-1")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_player_for_owner_player_not_found():
    # el jugador no existe
    mock_db = AsyncMock()
    mock_db.get.side_effect = [None]

    with pytest.raises(NotFoundError):
        await get_player_for_owner(mock_db, "player-1", MagicMock())


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_player_for_owner_club_not_found():
    # el jugador existe pero el club no
    player = MagicMock(club_id="club-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, None]

    with pytest.raises(NotFoundError):
        await get_player_for_owner(mock_db, "player-1", MagicMock())


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_player_for_owner_user_is_not_owner():
    # el club es de otro usuario
    player = MagicMock(club_id="club-1")
    club = MagicMock(owner_id="otro-usuario")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, club]

    with pytest.raises(ForbiddenError):
        await get_player_for_owner(mock_db, "player-1", user)


# ---------------------------------------------------------------------------------
# update_behavior
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_update_behavior_success():
    # todo válido, el comportamiento es del mismo club que el jugador
    player = MagicMock(club_id="club-1", behavior_id=None)
    club = MagicMock(owner_id="user-1")
    behavior = MagicMock(club_id="club-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, club, behavior]

    result = await update_behavior("behavior-1", mock_db, "player-1", user)

    assert result.behavior_id == "behavior-1"
    mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_update_behavior_behavior_not_found():
    # el comportamiento no existe
    player = MagicMock(club_id="club-1", behavior_id="viejo")
    club = MagicMock(owner_id="user-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, club, None]

    with pytest.raises(NotFoundError):
        await update_behavior("behavior-1", mock_db, "player-1", user)

    assert player.behavior_id == "viejo"  # no cambió
    mock_db.commit.assert_not_called()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_update_behavior_behavior_from_other_club():
    # el comportamiento pertenece a otro club
    player = MagicMock(club_id="club-1", behavior_id="viejo")
    club = MagicMock(owner_id="user-1")
    behavior = MagicMock(club_id="club-2")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [player, club, behavior]

    with pytest.raises(NotFoundError):
        await update_behavior("behavior-1", mock_db, "player-1", user)

    assert player.behavior_id == "viejo"
    mock_db.commit.assert_not_called()
