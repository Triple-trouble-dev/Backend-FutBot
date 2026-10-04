import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from futbot_server.core.database import DbSessionDep
from futbot_server.models.competition import Match
from futbot_server.models.enums import MatchStatus
from futbot_server.schemas.match import MatchCreatePayload, MatchGetPayload
from futbot_server.services.match import get_match_service
from futbot_server.services.sandbox.livematch import MatchController
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator

# Aca se guardan los partidos en curso
# Queda ver si lo dejamos aca o en otro lugar
active_matches: dict[str, dict[str, Any]] = {}

router = APIRouter(prefix="/matches", tags=["Partidos"])


@router.post("/create", status_code=201)
async def create_match(payload: MatchCreatePayload, db: DbSessionDep) -> dict[str, str]:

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
        home_score=None,
        away_score=None,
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

    return {"id": match_id_str, "message": "Match created and ready for connections"}


@router.websocket("/{match_id}/ws/watch")
async def match_stream(websocket: WebSocket, match_id: str) -> None:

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


# Endpoint para disparar el inicio del partido
@router.post("/{match_id}/start")
async def start_match(match_id: str, db: DbSessionDep) -> dict[str, str]:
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

    # Tarea de fondo que corre el partido
    async def run_match_task() -> None:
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

        del active_matches[match_id]

    asyncio.create_task(run_match_task())
    return {"status": "Match started"}


@router.get("/{match_id}", response_model=MatchGetPayload, status_code=200)
async def get_match_endpoint(match_id: str, db: DbSessionDep) -> MatchGetPayload:
    match = await get_match_service(db, match_id)
    return match
