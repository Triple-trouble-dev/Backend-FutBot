import asyncio
from typing import Any

from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.database import DbSessionDep
from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.club import Lineup, LineupPlayer
from futbot_server.models.competition import Match
from futbot_server.models.enums import LineupRole, MatchStatus
from futbot_server.models.player import Player
from futbot_server.schemas.match import MatchCreatePayload, MatchGetPayload
from futbot_server.services.inbox import mark_match_as_finished_service
from futbot_server.services.sandbox.livematch import MatchController
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator

active_matches: dict[str, dict[str, Any]] = {}


# --------------------------------------------------------------------------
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


# --------------------------------------------------------------------------
# Tarea de fondo que corre el partido
async def run_match_task(
    match_id: str, db: DbSessionDep, orchestrator: MatchOrchestrator, controller: MatchController
) -> None:
    await orchestrator.run()

    # Cuando el while loop de run() termina, enviamos el evento final
    await controller.ws_manager.broadcast({"event": "match_end"})

    final_match = await db.scalar(select(Match).where(Match.id == match_id))
    if final_match:
        final_match.status = MatchStatus.FINISHED
        final_match.home_score = orchestrator.state["score"]["home"]
        final_match.away_score = orchestrator.state["score"]["away"]
        final_match.match_time = orchestrator.state["match_time"]
        await db.commit()

        await mark_match_as_finished_service(db, match_id)

    del active_matches[match_id]


# --------------------------------------------------------------------------
async def create_match_service(db: AsyncSession, payload: MatchCreatePayload) -> str:
    new_match = Match(
        league_id=payload.league_id,
        type=payload.type,
        status="scheduled",
        round=payload.round,
        duration=payload.duration,
        match_time=0.0,
        home_club_id=payload.home_club_id,
        away_club_id=payload.away_club_id,
        home_lineup_id=payload.home_lineup_id,
        away_lineup_id=payload.away_lineup_id,
        home_score=0,
        away_score=0,
    )

    db.add(new_match)
    await db.commit()
    await db.refresh(new_match)

    match_id_str = str(new_match.id)

    state: dict[str, Any] = {
        "match_time": 0.0,
        "score": {"home": 0, "away": 0},
        "ball": {"position": [500.0, 300.0], "velocity": [0.0, 0.0]},
        "goals": {"home": [0.0, 300.0], "away": [1000.0, 300.0]},
        "players": payload.players,
    }

    orchestrator = MatchOrchestrator(state, payload.scripts, tps=30, duracion=payload.duration)
    controller = MatchController(orchestrator)

    active_matches[match_id_str] = {"orchestrator": orchestrator, "controller": controller}

    return match_id_str


async def match_stream_service(websocket: WebSocket, match_id: str) -> None:
    if match_id not in active_matches:
        await websocket.close(code=1008, reason="Match not found")
        return

    # Recuperamos el controller específico de este partido
    controller = active_matches[match_id]["controller"]
    await controller.ws_manager.connect(websocket)

    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action")

            # Pasamos los comandos al controller correspondiente
            if action == "change_behavior":
                controller.handle_change_behavior(data["bot_id"], data["new_script"])
            elif action == "substitute_player":
                controller.handle_substitute_player(
                    data["team"], data["out_id"], data["in_id"], data["in_data"]
                )

    except WebSocketDisconnect:
        controller.ws_manager.disconnect(websocket)


async def match_start_service(match_id: str, db: DbSessionDep) -> dict[str, str]:
    if match_id not in active_matches:
        raise HTTPException(status_code=404, detail="Match not found")

    orchestrator = active_matches[match_id]["orchestrator"]
    controller = active_matches[match_id]["controller"]

    db_match = await db.scalar(select(Match).where(Match.id == match_id))
    if not db_match:
        raise HTTPException(status_code=404, detail="Match not found in database")

    db_match.status = MatchStatus.IN_PROGRESS
    db_match.home_score = 0
    db_match.away_score = 0
    await db.commit()

    asyncio.create_task(run_match_task(match_id, db, orchestrator, controller))
    return {"status": "Match started"}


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
