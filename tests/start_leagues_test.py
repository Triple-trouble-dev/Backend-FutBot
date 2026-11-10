from itertools import combinations
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from futbot_server.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from futbot_server.models import League
from futbot_server.models.enums import LeagueStatus
from futbot_server.services.league import (
    generate_fixture,
    join_league_service,
    start_league_as_host_service,
    start_league_service,
)


# ---------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------
def membership(club_id: str, lineup_id: str = "lineup-1"):
    return MagicMock(club_id=club_id, lineup_id=lineup_id)


def assert_valid_fixture(club_ids, rounds):
    seen_pairs = set()

    for round_matches in rounds:
        clubs_in_round = []
        for home, away in round_matches:
            pair = frozenset((home, away))  # cjto inmutable
            assert pair not in seen_pairs, f"Partido repetido: {pair}"
            seen_pairs.add(pair)
            clubs_in_round.extend([home, away])

        assert len(clubs_in_round) == len(set(clubs_in_round)), (
            "Un club juega dos partidos en la misma ronda"
        )

    all_possible_pairs = {frozenset(pair) for pair in combinations(club_ids, 2)}
    assert seen_pairs == all_possible_pairs


def build_valid_lineup():
    lineup = MagicMock()
    lineup.starters = [
        MagicMock(id="p1", order=1),
        MagicMock(id="p2", order=2),
        MagicMock(id="p3", order=3),
    ]
    lineup.substitutes = ["p4", "p5", "p6"]
    lineup.formation = "1-1-1"
    return lineup


def build_valid_players():
    return [
        MagicMock(
            id=f"p{i}",
            club_id="club-X",
            is_active=True,
            behavior_id="behavior-1",
            name=f"Player{i}",
        )
        for i in range(1, 7)
    ]


def build_join_mocks(enrolled_club_ids):
    league = MagicMock(id="league-1", is_private=False, status=LeagueStatus.PENDING, max_teams=4)

    user = MagicMock()
    user.club = MagicMock(id="club-X")

    mock_db = AsyncMock()
    mock_db.get.return_value = league
    mock_db.add = MagicMock()

    clubs_result = MagicMock()
    clubs_result.scalars.return_value.all.return_value = enrolled_club_ids

    players_result = MagicMock()
    players_result.scalars.return_value.all.return_value = build_valid_players()

    mock_db.execute = AsyncMock(side_effect=[clubs_result, players_result])

    return mock_db, league, user


# ---------------------------------------------------------------------------------
# generate_fixture
# ---------------------------------------------------------------------------------
def test_generate_fixture_too_few_clubs_raises():
    with pytest.raises(ConflictError):
        generate_fixture(["club-A", "club-B"])


# ---------------------------------------------------------------------------------
def test_generate_fixture_even_clubs_fixture_valid():
    clubs = ["A", "B", "C", "D"]
    rounds = generate_fixture(clubs)

    assert len(rounds) == 3
    assert_valid_fixture(clubs, rounds)


# ---------------------------------------------------------------------------------
def test_generate_fixture_even_clubs_matches_per_round():
    clubs = ["A", "B", "C", "D"]
    rounds = generate_fixture(clubs)

    for round_matches in rounds:
        assert len(round_matches) == 2


# ---------------------------------------------------------------------------------
def test_generate_fixture_odd_clubs_fixture_valid():
    clubs = ["A", "B", "C", "D", "E"]
    rounds = generate_fixture(clubs)

    assert len(rounds) == 5
    assert_valid_fixture(clubs, rounds)


# ---------------------------------------------------------------------------------
def test_generate_fixture_odd_clubs_one_rests_per_round():
    clubs = ["A", "B", "C", "D", "E"]
    rounds = generate_fixture(clubs)

    for round_matches in rounds:
        assert len(round_matches) == 2


# ---------------------------------------------------------------------------------
# start_league_service
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_start_league_service_league_not_found():
    mock_db = AsyncMock()
    mock_db.get.return_value = None

    with pytest.raises(NotFoundError):
        await start_league_service(mock_db, "league-1")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_start_league_service_wrong_status_raises_conflict():
    league = MagicMock(status=LeagueStatus.IN_PROGRESS)
    mock_db = AsyncMock()
    mock_db.get.return_value = league

    with pytest.raises(ConflictError):
        await start_league_service(mock_db, "league-1")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_start_league_service_not_enough_clubs_raises_conflict():
    league = MagicMock(status=LeagueStatus.PENDING)
    mock_db = AsyncMock()
    mock_db.get.return_value = league

    query_result = MagicMock()
    query_result.scalars.return_value.all.return_value = [
        membership("club-A"),
        membership("club-B"),
    ]
    mock_db.execute.return_value = query_result

    with pytest.raises(ConflictError):
        await start_league_service(mock_db, "league-1")


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_start_league_service_success_sets_status_in_progress():
    league = MagicMock(status=LeagueStatus.PENDING, match_duration=180)
    mock_db = AsyncMock()
    mock_db.get.return_value = league
    mock_db.add_all = MagicMock()

    query_result = MagicMock()
    query_result.scalars.return_value.all.return_value = [
        membership("club-A"),
        membership("club-B"),
        membership("club-C"),
        membership("club-D"),
    ]
    mock_db.execute.return_value = query_result

    await start_league_service(mock_db, "league-1")

    assert league.status == LeagueStatus.IN_PROGRESS


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_start_league_service_success_creates_all_matches():
    league = MagicMock(status=LeagueStatus.PENDING, match_duration=180)
    mock_db = AsyncMock()
    mock_db.get.return_value = league
    mock_db.add_all = MagicMock()

    query_result = MagicMock()
    query_result.scalars.return_value.all.return_value = [
        membership("club-A"),
        membership("club-B"),
        membership("club-C"),
        membership("club-D"),
    ]
    mock_db.execute.return_value = query_result

    await start_league_service(mock_db, "league-1")

    mock_db.add_all.assert_called_once()
    matches = mock_db.add_all.call_args.args[0]
    assert len(matches) == 6


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_start_league_service_success_commits():
    league = MagicMock(status=LeagueStatus.PENDING, match_duration=180)
    mock_db = AsyncMock()
    mock_db.get.return_value = league
    mock_db.add_all = MagicMock()

    query_result = MagicMock()
    query_result.scalars.return_value.all.return_value = [
        membership("club-A"),
        membership("club-B"),
        membership("club-C"),
    ]
    mock_db.execute.return_value = query_result

    await start_league_service(mock_db, "league-1")

    mock_db.commit.assert_awaited_once()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_start_league_service_fetches_league():
    league = MagicMock(status=LeagueStatus.PENDING, match_duration=180)
    mock_db = AsyncMock()
    mock_db.get.return_value = league
    mock_db.add_all = MagicMock()

    query_result = MagicMock()
    query_result.scalars.return_value.all.return_value = [
        membership("club-A"),
        membership("club-B"),
        membership("club-C"),
    ]
    mock_db.execute.return_value = query_result

    with patch("futbot_server.services.league.run_league_rounds", new=AsyncMock()):
        await start_league_service(mock_db, "league-1")

    # Verificamos que se haya solicitado la liga, reflejando que check_league_existance
    # internamente envía options=None en tu rama actual en lugar de with_for_update=True
    mock_db.get.assert_called_with(League, "league-1", options=None)


# ---------------------------------------------------------------------------------
# start_league_as_host_service
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_start_league_as_host_service_league_not_found():
    mock_db = AsyncMock()
    mock_db.get.return_value = None
    user = MagicMock()

    with pytest.raises(NotFoundError):
        await start_league_as_host_service(mock_db, "league-1", user)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_start_league_as_host_service_not_owner_raises_forbidden():
    league = MagicMock(host_club_id="club-owner")
    mock_db = AsyncMock()
    mock_db.get.return_value = league
    user = MagicMock()
    user.club.id = "club-other"

    with pytest.raises(ForbiddenError):
        await start_league_as_host_service(mock_db, "league-1", user)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_start_league_as_host_service_owner_delegates_to_start_league_service():
    league = MagicMock(host_club_id="club-owner")
    mock_db = AsyncMock()
    mock_db.get.return_value = league
    user = MagicMock()
    user.club.id = "club-owner"

    with patch("futbot_server.services.league.start_league_service", new=AsyncMock()) as mock_start:
        await start_league_as_host_service(mock_db, "league-1", user)

        mock_start.assert_awaited_once_with(mock_db, "league-1")


# ---------------------------------------------------------------------------------
# start automatico
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_join_league_triggers_auto_start_when_last_club_joins():
    mock_db, league, user = build_join_mocks(enrolled_club_ids=["club-A", "club-B", "club-C"])
    lineup = build_valid_lineup()

    with patch("futbot_server.services.league.start_league_service", new=AsyncMock()) as mock_start:
        await join_league_service(mock_db, "league-1", user, lineup)

        mock_start.assert_awaited_once_with(mock_db, league.id)


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_join_league_does_not_trigger_auto_start_when_cupo_not_full():
    mock_db, league, user = build_join_mocks(enrolled_club_ids=["club-A"])
    lineup = build_valid_lineup()

    with patch("futbot_server.services.league.start_league_service", new=AsyncMock()) as mock_start:
        await join_league_service(mock_db, "league-1", user, lineup)

        mock_start.assert_not_awaited()


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_join_league_auto_start_failure_does_not_propagate():
    mock_db, league, user = build_join_mocks(enrolled_club_ids=["club-A", "club-B", "club-C"])
    lineup = build_valid_lineup()

    with patch(
        "futbot_server.services.league.start_league_service",
        new=AsyncMock(side_effect=Exception("boom")),
    ):
        await join_league_service(mock_db, "league-1", user, lineup)  # no debería tirar nada


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_join_league_auto_start_failure_still_commits_join():
    mock_db, league, user = build_join_mocks(enrolled_club_ids=["club-A", "club-B", "club-C"])
    lineup = build_valid_lineup()

    with patch(
        "futbot_server.services.league.start_league_service",
        new=AsyncMock(side_effect=Exception("boom")),
    ):
        await join_league_service(mock_db, "league-1", user, lineup)

        mock_db.commit.assert_awaited_once()
