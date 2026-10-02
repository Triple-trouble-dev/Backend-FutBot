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
async def test_get_lineup_players_starters_applies_order_by():
    club = MagicMock(lineup_id="lineup-1")

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    await get_lineup_players(mock_db, club, LineupRole.STARTER)

    # call args retorna una lista de argumento - nombre
    # nos quedamos con el primer elem y con el arg
    called_query = mock_db.execute.call_args[0][0]
    assert "ORDER BY" in str(called_query).upper()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_players_substitutes_no_order_by():
    club = MagicMock(lineup_id="lineup-1")

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    await get_lineup_players(mock_db, club, LineupRole.SUBSTITUTE)

    called_query = mock_db.execute.call_args[0][0]
    assert "ORDER BY" not in str(called_query).upper()


# ---------------------------------------------------------------------------------
# get_lineup
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_success():
    club = MagicMock(id="club-1", owner_id="user-1", lineup_id="lineup-1")
    lineup = MagicMock(positions="1-1-1")
    user = MagicMock(id="user-1")

    starter_1 = MagicMock(id="starter_1", order=1, player_id="PLAYER_1")
    starter_2 = MagicMock(id="starter_2", order=2, player_id="PLAYER_2")
    starter_3 = MagicMock(id="starter_3", order=3, player_id="PLAYER_3")

    substitute_1 = MagicMock(player_id="sub_1")
    substitute_2 = MagicMock(player_id="sub_2")
    substitute_3 = MagicMock(player_id="sub_3")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [club, lineup]

    mock_result_starters = MagicMock()
    mock_result_starters.scalars.return_value.all.return_value = [starter_1, starter_2, starter_3]
    mock_result_substitutes = MagicMock()
    mock_result_substitutes.scalars.return_value.all.return_value = [
        substitute_1,
        substitute_2,
        substitute_3,
    ]

    mock_db.execute.side_effect = [mock_result_substitutes, mock_result_starters]

    result = await get_lineup(mock_db, "club-1", user)

    assert isinstance(result, GetLineupResponse)
    assert result.formation == "1-1-1"

    assert len(result.starters) == 3
    assert result.starters[0].id == "PLAYER_1"
    assert result.starters[0].order == 1
    assert result.starters[1].id == "PLAYER_2"
    assert result.starters[1].order == 2
    assert result.starters[2].id == "PLAYER_3"
    assert result.starters[2].order == 3

    assert result.substitutes == ["sub_1", "sub_2", "sub_3"]


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_lineup_not_found():
    # el club existe, pero su lineup no se encuentra,
    # no deberia pasar pero por si las moscas
    club = MagicMock(id="club-1", owner_id="user-1", lineup_id="lineup-1")
    user = MagicMock(id="user-1")

    mock_db = AsyncMock()
    mock_db.get.side_effect = [club, None]

    with pytest.raises(NotFoundError):
        await get_lineup(mock_db, "club-1", user)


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
