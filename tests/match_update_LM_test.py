# Test de Update League Membership al finalizar un partido
from unittest.mock import AsyncMock, MagicMock

import pytest

from futbot_server.core.exceptions import NotFoundError
from futbot_server.models import MatchType
from futbot_server.services.match import _calculate_match_points, update_league_membership


# ----------Auxiliares--------------
# LeagueMembeship con valores mockeados
def _membership(club_id: str) -> MagicMock:
    return MagicMock(
        club_id=club_id,
        matches_played=0,
        points=0,
        wins=0,
        draws=0,
        losses=0,
        goals_for=0,
        goals_against=0,
        penalty_goals_for=0,
        penalty_goals_against=0,
    )


# --------------TESTS-------------------
# testeo de funcion pura: _calculate_match_points
@pytest.mark.parametrize(
    "gf, ga, pf, pa, expected",
    [
        (2, 1, None, None, (3, 1, 0, 0, 2, 1, 0, 0)),
        (0, 1, None, None, (0, 0, 0, 1, 0, 1, 0, 0)),
        (1, 1, None, None, (1, 0, 1, 0, 1, 1, 0, 0)),
        (1, 1, 4, 3, (3, 1, 0, 0, 1, 1, 4, 3)),
        (1, 1, 3, 4, (0, 0, 0, 1, 1, 1, 3, 4)),
        (2, 1, 0, 0, (3, 1, 0, 0, 2, 1, 0, 0)),
    ],
)
def test_calculate_match_points(gf: int, ga: int, pf: int, pa: int, expected: int) -> None:
    r = _calculate_match_points(gf, ga, pf, pa)
    assert (
        r.points,
        r.wins,
        r.draws,
        r.losses,
        r.goals_for,
        r.goals_against,
        r.penalty_goals_for,
        r.penalty_goals_agains,
    ) == expected


# los partidos amistosos no actualizan LeagueMembership
@pytest.mark.asyncio
async def test_friendlies_match_does_not_update_league_membership() -> None:
    db = AsyncMock()
    match = MagicMock(
        typo=MatchType.FRIENDLY,
        league_id=None,
    )

    await update_league_membership(db, match)
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_league_membership_missing_club() -> None:

    # obtengo una sola membership en vez de dos
    home_membership = MagicMock(club_id="c1")

    home_m = MagicMock()
    home_m.scalars.return_value.all.return_value = [home_membership]

    db = AsyncMock()
    db.execute.return_value = home_m

    match = MagicMock(
        type=MatchType.LEAGUE,
        league_id="l1",
        home_club_id="home",
        away_club_id="away",
    )

    with pytest.raises(NotFoundError):
        await update_league_membership(db, match)


# se actualizan correctamnte LeagueMembeship de los clubes
@pytest.mark.parametrize(
    "hs, aws, hp, ap, expected_home, expected_away",
    [
        (
            3,
            1,
            None,
            None,
            # (matches, points, wins, draws, losses,
            # goals_for, goals_against, penalties_for, penalties_against)
            (1, 3, 1, 0, 0, 3, 1, 0, 0),
            (1, 0, 0, 0, 1, 1, 3, 0, 0),
        ),
        (
            1,
            1,
            4,
            3,
            (1, 3, 1, 0, 0, 1, 1, 4, 3),
            (1, 0, 0, 0, 1, 1, 1, 3, 4),
        ),
    ],
)
@pytest.mark.asyncio
async def test_update_league_membership(
    hs: int, aws: int, hp: int | None, ap: int | None, expected_home, expected_away
) -> None:

    # Memberships de home y away
    home = _membership("home")
    away = _membership("away")

    league_memberships = MagicMock()
    league_memberships.scalars.return_value.all.return_value = [home, away]

    # creo la base de datos con las membeship para pasarle a la funcion
    bd = AsyncMock()
    bd.execute.return_value = league_memberships

    # creo el partido para pasarle a la funcion
    match = MagicMock(
        league_id="l1",
        type=MatchType.LEAGUE,
        home_club_id="home",
        away_club_id="away",
        home_score=hs,
        away_score=aws,
        home_penalty_score=hp,
        away_penalty_score=ap,
    )

    await update_league_membership(bd, match)

    # Local
    # Assert - Local
    assert home.matches_played == 1
    assert home.points == expected_home[1]
    assert home.wins == expected_home[2]
    assert home.draws == expected_home[3]
    assert home.losses == expected_home[4]
    assert home.goals_for == expected_home[5]
    assert home.goals_against == expected_home[6]
    assert home.penalty_goals_for == expected_home[7]
    assert home.penalty_goals_against == expected_home[8]

    # Assert - Visitante
    assert away.matches_played == 1
    assert away.points == expected_away[1]
    assert away.wins == expected_away[2]
    assert away.draws == expected_away[3]
    assert away.losses == expected_away[4]
    assert away.goals_for == expected_away[5]
    assert away.goals_against == expected_away[6]
    assert away.penalty_goals_for == expected_away[7]  # 1==3
    assert away.penalty_goals_against == expected_away[8]
