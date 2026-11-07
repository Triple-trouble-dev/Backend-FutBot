# tests/unit/clubs/test_get_club.py
from unittest.mock import AsyncMock, MagicMock

import pytest

from futbot_server.core.exceptions import NotFoundError
from futbot_server.schemas.club import GetClubResponse
from futbot_server.services.club import get_club_service


def make_club(club_id="club-1", name="River", avatar="a.png", primary="#fff", secondary="#000"):
    club = MagicMock()
    club.id = club_id
    club.name = name
    club.avatar_url = avatar
    club.primary_color = primary
    club.secondary_color = secondary
    return club


def make_stats(matches_played=0, wins=0, losses=0, draws=0, goals_for=0, goals_against=0):
    stats = MagicMock()
    stats.matches_played = matches_played
    stats.wins = wins
    stats.losses = losses
    stats.draws = draws
    stats.goals_for = goals_for
    stats.goals_against = goals_against
    return stats


def make_user(club_id=None):
    user = MagicMock()
    if club_id is None:
        user.club = None
    else:
        user.club = MagicMock()
        user.club.id = club_id
    return user


def mock_db(club, stats_scalar_result):
    db = AsyncMock()
    db.get.return_value = club

    execute_result = MagicMock()
    execute_result.scalar_one_or_none.return_value = stats_scalar_result
    db.execute.return_value = execute_result

    return db


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_not_found_raises_404():
    db = mock_db(club=None, stats_scalar_result=None)
    user = make_user()

    with pytest.raises(NotFoundError):
        await get_club_service(db, "club-inexistente", user)

    db.get.assert_awaited_once()
    db.execute.assert_not_called()  # no debería ni consultar stats si el club no existe


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_without_stats_row_returns_zeroes():
    club = make_club()
    db = mock_db(club=club, stats_scalar_result=None)
    user = make_user()

    result = await get_club_service(db, club.id, user)

    assert isinstance(result, GetClubResponse)
    assert result.matches_played == 0
    assert result.wins == 0
    assert result.draws == 0
    assert result.losses == 0
    assert result.goals_scored == 0
    assert result.goals_conceded == 0
    assert result.win_rate == 0.0


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_with_stats_but_zero_matches_played_returns_win_rate_zero():
    club = make_club()
    stats = make_stats(matches_played=0, wins=0, losses=0, draws=0, goals_for=0, goals_against=0)
    db = mock_db(club=club, stats_scalar_result=stats)
    user = make_user()

    result = await get_club_service(db, club.id, user)

    assert result.matches_played == 0
    assert result.win_rate == 0.0


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_maps_stats_fields_correctly():
    club = make_club()
    stats = make_stats(matches_played=10, wins=6, losses=2, draws=2, goals_for=20, goals_against=10)

    db = mock_db(club=club, stats_scalar_result=stats)
    user = make_user()

    result = await get_club_service(db, club.id, user)

    assert result.matches_played == 10
    assert result.wins == 6
    assert result.losses == 2
    assert result.draws == 2  # 10 - 6 - 2
    assert result.goals_scored == 20
    assert result.goals_conceded == 10
    assert result.win_rate == pytest.approx(6 / 10)


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_all_draws_has_zero_win_rate_but_counts_matches_played():
    club = make_club()
    stats = make_stats(matches_played=5, wins=0, losses=0, draws=5, goals_for=5, goals_against=5)
    db = mock_db(club=club, stats_scalar_result=stats)
    user = make_user()

    result = await get_club_service(db, club.id, user)

    assert result.matches_played == 5
    assert result.draws == 5
    assert result.wins == 0
    assert result.losses == 0
    assert result.win_rate == 0.0


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_my_club_true_when_user_owns_club():
    club = make_club(club_id="club-1")
    stats = make_stats()
    db = mock_db(club=club, stats_scalar_result=stats)
    user = make_user(club_id="club-1")

    result = await get_club_service(db, "club-1", user)

    assert result.my_club is True


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_my_club_false_when_different_club():
    club = make_club(club_id="club-1")
    stats = make_stats()
    db = mock_db(club=club, stats_scalar_result=stats)
    user = make_user(club_id="club-2")

    result = await get_club_service(db, "club-1", user)

    assert result.my_club is False


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_my_club_false_when_user_has_no_club():
    club = make_club(club_id="club-1")
    stats = make_stats()
    db = mock_db(club=club, stats_scalar_result=stats)
    user = make_user(club_id=None)

    result = await get_club_service(db, "club-1", user)

    assert result.my_club is False


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_returns_correct_base_fields():
    club = make_club(
        club_id="club-9",
        name="MartisClub",
        avatar="marti.png",
        primary="#CA80C0",
        secondary="#FF7B00",
    )
    stats = make_stats()
    db = mock_db(club=club, stats_scalar_result=stats)
    user = make_user()

    result = await get_club_service(db, "club-9", user)

    assert result.id == "club-9"
    assert result.name == "MartisClub"
    assert result.avatar_url == "marti.png"
    assert result.primary_color == "#CA80C0"
    assert result.secondary_color == "#FF7B00"
