from unittest.mock import AsyncMock, MagicMock

import pytest

from futbot_server.core.exceptions import ForbiddenError, NotFoundError
from futbot_server.models.enums import LineupRole
from futbot_server.schemas.club import GetLineupResponse
from futbot_server.services.club import get_lineup, get_lineup_players


# ---------------------------------------------------------------------------------
# get_lineup_players
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_players_starters_are_ordered():
    # Confirma que para STARTER se aplica order_by,
    # NO SE PRUEBA QUE REALMENTE ORDENA, ie la query
    club = MagicMock(lineup_id="lineup-1")

    starter_1 = MagicMock(player_id="p1", order=1)
    starter_2 = MagicMock(player_id="p2", order=2)

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [starter_1, starter_2]

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    result = await get_lineup_players(mock_db, club, LineupRole.STARTER)

    assert result == [starter_1, starter_2]
    mock_db.execute.assert_called_once()


# ---------------------------------------------------------------------------------
# get_lineup
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_success():
    club = MagicMock(id="club-1", owner_id="user-1", lineup_id="lineup-1")
    lineup = MagicMock(positions="1-1-1")
    user = MagicMock(id="user-1")

    starter = MagicMock(id="lp-1", order=1, player_id="player-1")
    substitute = MagicMock(player_id="player-2")

    mock_db = AsyncMock()

    mock_db.get.side_effect = [club, lineup]

    mock_result_starters = MagicMock()
    mock_result_starters.scalars.return_value.all.return_value = [starter]
    mock_result_substitutes = MagicMock()
    mock_result_substitutes.scalars.return_value.all.return_value = [substitute]

    mock_db.execute.side_effect = [mock_result_substitutes, mock_result_starters]

    result = await get_lineup(mock_db, "club-1", user)

    assert isinstance(result, GetLineupResponse)
    assert result.formation == "1-1-1"
    assert len(result.starters) == 1
    assert result.starters[0].id == "lp-1"
    assert result.starters[0].order == 1
    assert result.substitutes == ["player-2"]


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_club_not_found():
    mock_db = AsyncMock()
    mock_db.get.return_value = None

    with pytest.raises(NotFoundError):
        await get_lineup(mock_db, "club-inexistente", MagicMock(id="user-1"))


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_user_is_not_owner():
    club = MagicMock(id="club-1", owner_id="otro-usuario")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.return_value = club

    with pytest.raises(ForbiddenError):
        await get_lineup(mock_db, "club-1", user)
