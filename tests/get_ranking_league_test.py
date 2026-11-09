from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from futbot_server.models import LeagueStatus
from futbot_server.services.league import get_ranking_by_league


def make_membership_and_club(club_id, name, points, wins, draws, losses, goals_for, goals_against):
    club = MagicMock()
    club.id = club_id
    club.name = name
    club.avatar_url = "avatar.png"

    membership = MagicMock()
    membership.points = points
    membership.wins = wins
    membership.draws = draws
    membership.losses = losses
    membership.goals_for = goals_for
    membership.goals_against = goals_against
    return membership, club


def mock_db(rows):
    db = AsyncMock()
    result_mock = MagicMock()
    result_mock.all.return_value = rows
    db.execute.return_value = result_mock
    return db


def make_league(league_id="league-1", status=LeagueStatus.IN_PROGRESS):
    league = MagicMock()
    league.id = league_id
    league.status = status
    return league


def make_user(club_id=None):
    user = MagicMock()
    club = MagicMock()
    club.id = club_id
    user.club = club
    return user


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_ranking_sorts_by_points_then_goal_difference():
    rows = [
        make_membership_and_club(
            "club-b", "River", points=10, wins=3, draws=1, losses=0, goals_for=5, goals_against=3
        ),
        make_membership_and_club(
            "club-a", "Boca", points=10, wins=3, draws=1, losses=0, goals_for=8, goals_against=3
        ),
    ]
    db = mock_db(rows)
    user = make_user()

    with patch(
        "futbot_server.services.league.check_league_existance",
        new=AsyncMock(return_value=make_league()),
    ):
        result = await get_ranking_by_league(db, "league-1", user)

    assert [item.club_id for item in result.items] == ["club-a", "club-b"]
    assert result.items[0].position == 1
    assert result.items[1].position == 2


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_ranking_league_not_started_returns_zeroed_stats():
    rows = [
        make_membership_and_club(
            "club-a", "Boca", points=99, wins=10, draws=0, losses=0, goals_for=50, goals_against=1
        )
    ]
    db = mock_db(rows)
    user = make_user()

    with patch(
        "futbot_server.services.league.check_league_existance",
        new=AsyncMock(return_value=make_league(status=LeagueStatus.PENDING)),
    ):
        result = await get_ranking_by_league(db, "league-1", user)

    item = result.items[0]
    assert item.points == 0
    assert item.wins == 0
    assert item.goals_for == 0


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_ranking_marks_is_user_club():
    rows = [
        make_membership_and_club(
            "club-1", "Boca", points=10, wins=3, draws=1, losses=0, goals_for=5, goals_against=3
        )
    ]
    db = mock_db(rows)
    user = make_user(club_id="club-1")

    with patch(
        "futbot_server.services.league.check_league_existance",
        new=AsyncMock(return_value=make_league()),
    ):
        result = await get_ranking_by_league(db, "league-1", user)

    assert result.items[0].is_user_club is True
