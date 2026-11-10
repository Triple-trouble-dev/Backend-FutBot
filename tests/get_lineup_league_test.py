from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.enums import LineupRole
from futbot_server.schemas.lineup import LineupSchema
from futbot_server.services.league import get_lineup_by_league


def _make_lineup_player(player_id: str, role: LineupRole, order: int | None = None) -> MagicMock:
    lp = MagicMock()
    lp.role = role
    lp.order = order
    lp.player = MagicMock(id=player_id)
    return lp


def _make_club(club_id: str = "club-1") -> MagicMock:
    return MagicMock(id=club_id)


def _make_user(user_id: str = "user-1") -> MagicMock:
    return MagicMock(id=user_id)


def _make_db_with_club(club: MagicMock | None) -> AsyncMock:
    mock_db = AsyncMock()
    club_result = MagicMock()
    club_result.scalar_one_or_none.return_value = club
    mock_db.execute.return_value = club_result
    return mock_db


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_by_league_success() -> None:
    club = _make_club()
    user = _make_user()
    mock_db = _make_db_with_club(club)

    lineup = MagicMock()
    lineup.positions = "1-1-1"
    lineup.lineup_players = [
        _make_lineup_player("p1", LineupRole.STARTER, order=1),
        _make_lineup_player("p2", LineupRole.STARTER, order=2),
        _make_lineup_player("p3", LineupRole.STARTER, order=3),
        _make_lineup_player("p4", LineupRole.SUBSTITUTE),
        _make_lineup_player("p5", LineupRole.SUBSTITUTE),
        _make_lineup_player("p6", LineupRole.SUBSTITUTE),
    ]
    membership = MagicMock()
    membership.lineup = lineup
    with (
        patch("futbot_server.services.league.check_league_existance", new=AsyncMock()),
        patch(
            "futbot_server.services.league.get_league_membership",
            new=AsyncMock(return_value=membership),
        ),
    ):
        result = await get_lineup_by_league(db=mock_db, league_id="league-1", current_user=user)

    assert isinstance(result, LineupSchema)
    assert result.formation == "1-1-1"
    assert len(result.starters) == 3
    assert result.starters[0].id == "p1"
    assert result.starters[0].order == 1
    assert result.substitutes == ["p4", "p5", "p6"]


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_by_league_league_not_found() -> None:
    mock_db = _make_db_with_club(_make_club())
    user = _make_user()

    with patch(
        "futbot_server.services.league.check_league_existance",
        new=AsyncMock(side_effect=NotFoundError(message="La liga no existe")),
    ):
        with pytest.raises(NotFoundError) as exc_info:
            await get_lineup_by_league(db=mock_db, league_id="inexistente", current_user=user)

    assert "La liga no existe" in str(exc_info.value.message)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_by_league_user_without_club() -> None:
    mock_db = _make_db_with_club(None)
    user = _make_user()

    with patch("futbot_server.services.league.check_league_existance", new=AsyncMock()):
        with pytest.raises(NotFoundError) as exc_info:
            await get_lineup_by_league(db=mock_db, league_id="league-1", current_user=user)

    assert "Su club no existe" in str(exc_info.value.message)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_lineup_by_league_club_not_in_league() -> None:
    mock_db = _make_db_with_club(_make_club())
    user = _make_user()

    with (
        patch("futbot_server.services.league.check_league_existance", new=AsyncMock()),
        patch(
            "futbot_server.services.league.get_league_membership",
            new=AsyncMock(return_value=None),
        ),
    ):
        with pytest.raises(NotFoundError) as exc_info:
            await get_lineup_by_league(db=mock_db, league_id="league-1", current_user=user)

    assert "Su club no participa de esta liga" in str(exc_info.value.message)
