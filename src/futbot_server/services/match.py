from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.club import Lineup, LineupPlayer
from futbot_server.models.competition import Match
from futbot_server.models.enums import LineupRole
from futbot_server.models.player import Player
from futbot_server.schemas.match import MatchGetPayload


async def get_match_service(db: AsyncSession, match_id: str) -> MatchGetPayload:
    #    (Club -> Lineup -> LineupPlayer -> Player -> Behavior)
    match = await db.get(
        Match,
        match_id,
        options=[
            selectinload(Match.home_club),
            selectinload(Match.away_club),
            # Carga completa para el local
            selectinload(Match.home_lineup)
            .selectinload(Lineup.lineup_players)
            .selectinload(LineupPlayer.player)
            .selectinload(Player.behavior),
            # Carga completa para el visitante
            selectinload(Match.away_lineup)
            .selectinload(Lineup.lineup_players)
            .selectinload(LineupPlayer.player)
            .selectinload(Player.behavior),
        ],
    )

    if match is None:
        raise NotFoundError("Partido no encontrado")

    # Se deberia refactorizar en algun momento...
    def map_lineup(lineup: Lineup | None) -> dict[str, Any] | None:
        if not lineup:
            return None

        return {
            "formation": lineup.positions,  # Utilizamos positions en lugar de formation
            "starters": [
                {
                    "id": str(lp.player.id),
                    "name": lp.player.name,
                    "number": lp.player.number,
                    "order": lp.order,
                    "behavior": {
                        "id": str(lp.player.behavior.id),
                        "name": lp.player.behavior.name,
                        "code": lp.player.behavior.code,
                    }
                    if lp.player.behavior
                    else None,
                }
                # Filtramos usando Enum LineupRole
                for lp in lineup.lineup_players
                if lp.role == LineupRole.STARTER
            ],
            "substitutes": [
                {
                    "id": str(lp.player.id),
                    "name": lp.player.name,
                    "number": lp.player.number,
                    "behavior": {
                        "id": str(lp.player.behavior.id),
                        "name": lp.player.behavior.name,
                        "code": lp.player.behavior.code,
                    }
                    if lp.player.behavior
                    else None,
                }
                # Filtramos los suplentes
                for lp in lineup.lineup_players
                if lp.role == LineupRole.SUBSTITUTE
            ],
        }

    return MatchGetPayload(
        id=str(match.id),
        league_id=str(match.league_id) if match.league_id else None,
        status=match.status,
        round=match.round or 0,
        duration=match.duration,
        match_time=match.match_time,
        home={
            "id": str(match.home_club_id),
            "name": match.home_club.name,
            "avatar_url": match.home_club.avatar_url,
            "score": match.home_score,
            "lineup": map_lineup(match.home_lineup),
        },
        away={
            "id": str(match.away_club_id),
            "name": match.away_club.name,
            "avatar_url": match.away_club.avatar_url,
            "score": match.away_score,
            "lineup": map_lineup(match.away_lineup),
        },
    )
