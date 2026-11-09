from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.enums import LeagueStatus, MatchStatus
from futbot_server.schemas.club import GetClubResponse
from futbot_server.services.club import (
    get_club_service,
    get_item_leagues_for_club,
    get_position_ranking,
    get_ten_matches,
)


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


def make_league(league_id="league-1", name="Liga Pro", status=LeagueStatus.FINISHED):
    league = MagicMock()
    league.id = league_id
    league.name = name
    league.status = status
    return league


def make_club_statistics(
    club_id="club-1", points=0, goals_for=0, goals_against=0, matches_played=1
):
    stats = MagicMock()
    stats.club_id = club_id
    stats.points = points
    stats.goals_for = goals_for
    stats.goals_against = goals_against
    stats.matches_played = matches_played
    return stats


def make_match(
    match_id="match-1",
    status=MatchStatus.FINISHED,
    home_club_id="club-1",
    away_club_id="club-2",
    home_score=1,
    away_score=0,
):
    match = MagicMock()
    match.id = match_id
    match.status = status
    match.home_club_id = home_club_id
    match.away_club_id = away_club_id
    match.home_score = home_score
    match.away_score = away_score
    match.home_club = MagicMock()
    match.home_club.name = "Home Club"
    match.home_club.avatar_url = "home.png"
    match.home_club.primary_color = "#FFFFFF"
    match.home_club.secondary_color = "#000000"
    match.away_club = MagicMock()
    match.away_club.name = "Away Club"
    match.away_club.avatar_url = "away.png"
    match.away_club.primary_color = "#FF0000"
    match.away_club.secondary_color = "#0000FF"
    return match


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

    with (
        patch("futbot_server.services.club.get_position_ranking", new=AsyncMock(return_value=None)),
        patch(
            "futbot_server.services.club.get_item_leagues_for_club", new=AsyncMock(return_value=[])
        ),
        patch("futbot_server.services.club.get_ten_matches", new=AsyncMock(return_value=[])),
    ):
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

    with (
        patch("futbot_server.services.club.get_position_ranking", new=AsyncMock(return_value=None)),
        patch(
            "futbot_server.services.club.get_item_leagues_for_club", new=AsyncMock(return_value=[])
        ),
        patch("futbot_server.services.club.get_ten_matches", new=AsyncMock(return_value=[])),
    ):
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

    with (
        patch("futbot_server.services.club.get_position_ranking", new=AsyncMock(return_value=3)),
        patch(
            "futbot_server.services.club.get_item_leagues_for_club", new=AsyncMock(return_value=[])
        ),
        patch("futbot_server.services.club.get_ten_matches", new=AsyncMock(return_value=[])),
    ):
        result = await get_club_service(db, club.id, user)

    assert result.matches_played == 10
    assert result.wins == 6
    assert result.losses == 2
    assert result.draws == 2  # 10 - 6 - 2
    assert result.goals_scored == 20
    assert result.goals_conceded == 10
    assert result.win_rate == pytest.approx(6 / 10)
    assert result.ranking_position == 3


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_all_draws_has_zero_win_rate_but_counts_matches_played():
    club = make_club()
    stats = make_stats(matches_played=5, wins=0, losses=0, draws=5, goals_for=5, goals_against=5)
    db = mock_db(club=club, stats_scalar_result=stats)
    user = make_user()

    with (
        patch("futbot_server.services.club.get_position_ranking", new=AsyncMock(return_value=None)),
        patch(
            "futbot_server.services.club.get_item_leagues_for_club", new=AsyncMock(return_value=[])
        ),
        patch("futbot_server.services.club.get_ten_matches", new=AsyncMock(return_value=[])),
    ):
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

    with (
        patch("futbot_server.services.club.get_position_ranking", new=AsyncMock(return_value=None)),
        patch(
            "futbot_server.services.club.get_item_leagues_for_club", new=AsyncMock(return_value=[])
        ),
        patch("futbot_server.services.club.get_ten_matches", new=AsyncMock(return_value=[])),
    ):
        result = await get_club_service(db, "club-1", user)

    assert result.my_club is True


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_my_club_false_when_different_club():
    club = make_club(club_id="club-1")
    stats = make_stats()
    db = mock_db(club=club, stats_scalar_result=stats)
    user = make_user(club_id="club-2")

    with (
        patch("futbot_server.services.club.get_position_ranking", new=AsyncMock(return_value=None)),
        patch(
            "futbot_server.services.club.get_item_leagues_for_club", new=AsyncMock(return_value=[])
        ),
        patch("futbot_server.services.club.get_ten_matches", new=AsyncMock(return_value=[])),
    ):
        result = await get_club_service(db, "club-1", user)

    assert result.my_club is False


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_club_my_club_false_when_user_has_no_club():
    club = make_club(club_id="club-1")
    stats = make_stats()
    db = mock_db(club=club, stats_scalar_result=stats)
    user = make_user(club_id=None)

    with (
        patch("futbot_server.services.club.get_position_ranking", new=AsyncMock(return_value=None)),
        patch(
            "futbot_server.services.club.get_item_leagues_for_club", new=AsyncMock(return_value=[])
        ),
        patch("futbot_server.services.club.get_ten_matches", new=AsyncMock(return_value=[])),
    ):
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

    with (
        patch("futbot_server.services.club.get_position_ranking", new=AsyncMock(return_value=None)),
        patch(
            "futbot_server.services.club.get_item_leagues_for_club", new=AsyncMock(return_value=[])
        ),
        patch("futbot_server.services.club.get_ten_matches", new=AsyncMock(return_value=[])),
    ):
        result = await get_club_service(db, "club-9", user)

    assert result.id == "club-9"
    assert result.name == "MartisClub"
    assert result.avatar_url == "marti.png"
    assert result.primary_color == "#CA80C0"
    assert result.secondary_color == "#FF7B00"


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_item_leagues_for_club_returns_mapped_items():
    leagues = [
        make_league(league_id="l1", name="Liga A", status=LeagueStatus.FINISHED),
        make_league(league_id="l2", name="Liga B", status=LeagueStatus.IN_PROGRESS),
    ]
    result_mock = MagicMock()
    result_mock.scalars.return_value.all.return_value = leagues

    db = AsyncMock()
    db.execute.return_value = result_mock

    result = await get_item_leagues_for_club(db, "club-1")

    assert len(result) == 2
    assert result[0].id == "l1"
    assert result[0].name == "Liga A"
    assert result[0].status == LeagueStatus.FINISHED
    assert result[1].id == "l2"
    assert result[1].name == "Liga B"
    assert result[1].status == LeagueStatus.IN_PROGRESS


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_item_leagues_for_club_empty_when_no_leagues():
    result_mock = MagicMock()
    result_mock.scalars.return_value.all.return_value = []

    db = AsyncMock()
    db.execute.return_value = result_mock

    result = await get_item_leagues_for_club(db, "club-1")

    assert result == []


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_ten_matches_fills_with_in_progress_first():
    in_progress_matches = [
        make_match(match_id=f"prog{i}", status=MatchStatus.IN_PROGRESS) for i in range(3)
    ]
    finished_matches = [
        make_match(match_id=f"finished{i}", status=MatchStatus.FINISHED) for i in range(7)
    ]

    result_p = MagicMock()
    result_p.scalars.return_value.all.return_value = in_progress_matches

    result_f = MagicMock()
    result_f.scalars.return_value.all.return_value = finished_matches

    db = AsyncMock()
    db.execute.side_effect = [result_p, result_f]

    result = await get_ten_matches(db, "club-1")

    assert len(result) == 10
    assert db.execute.await_count == 2


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_ten_matches_does_not_query_finished_when_ten_in_progress():
    in_progress_matches = [
        make_match(match_id=f"prog{i}", status=MatchStatus.IN_PROGRESS) for i in range(10)
    ]

    result_p = MagicMock()
    result_p.scalars.return_value.all.return_value = in_progress_matches

    db = AsyncMock()
    db.execute.return_value = result_p

    result = await get_ten_matches(db, "club-1")

    assert len(result) == 10
    db.execute.assert_awaited_once()


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_ten_matches_maps_fields_correctly():
    match = make_match(
        match_id="m1",
        status=MatchStatus.FINISHED,
        home_club_id="club-1",
        away_club_id="club-2",
        home_score=3,
        away_score=1,
    )

    result_p = MagicMock()
    result_p.scalars.return_value.all.return_value = []

    result_f = MagicMock()
    result_f.scalars.return_value.all.return_value = [match]

    db = AsyncMock()
    db.execute.side_effect = [result_p, result_f]

    result = await get_ten_matches(db, "club-1")

    assert len(result) == 1
    item = result[0]
    assert item.id == "m1"
    assert item.status == MatchStatus.FINISHED
    assert item.home.id == "club-1"
    assert item.home.score == 3
    assert item.away.id == "club-2"
    assert item.away.score == 1


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_position_ranking_returns_correct_position():
    all_stats = [
        make_club_statistics(club_id="club-top", points=30, goals_for=10, goals_against=2),
        make_club_statistics(club_id="club-1", points=20, goals_for=5, goals_against=3),
        make_club_statistics(club_id="club-last", points=10, goals_for=2, goals_against=8),
    ]

    result_mock = MagicMock()
    result_mock.scalars.return_value.all.return_value = all_stats

    db = AsyncMock()
    db.execute.return_value = result_mock

    position = await get_position_ranking(db, "club-1")

    assert position == 2


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_position_ranking_tiebreak_by_goals_for():
    all_stats = [
        make_club_statistics(club_id="club-a", points=20, goals_for=5, goals_against=3),
        make_club_statistics(club_id="club-b", points=20, goals_for=8, goals_against=3),
    ]

    result_mock = MagicMock()
    result_mock.scalars.return_value.all.return_value = all_stats

    db = AsyncMock()
    db.execute.return_value = result_mock

    position_b = await get_position_ranking(db, "club-b")
    position_a = await get_position_ranking(db, "club-a")

    assert position_b == 1
    assert position_a == 2


# ---------------------------------------------------------
@pytest.mark.asyncio
async def test_get_position_ranking_returns_none_when_club_not_in_ranking():
    result_mock = MagicMock()
    result_mock.scalars.return_value.all.return_value = []

    db = AsyncMock()
    db.execute.return_value = result_mock

    position = await get_position_ranking(db, "club-sin-partidos")

    assert position is None
