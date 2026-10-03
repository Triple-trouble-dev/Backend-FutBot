import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from futbot_server.schemas.match import MatchCreatePayload
from futbot_server.services.sandbox.livematch import MatchController
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator

# Aca se guardan los partidos en curso
# Queda ver si lo dejamos aca o en otro lugar
active_matches: dict[str, dict[str, Any]] = {}

router = APIRouter(prefix="/matches", tags=["Partidos"])


@router.post("/{match_id}/create")
async def create_match(match_id: str, payload: MatchCreatePayload) -> dict[str, str]:
    if match_id in active_matches:
        raise HTTPException(status_code=400, detail="Match already exists")

    state: dict[str, Any] = {
        "match_time": 0.0,
        "score": {"home": 0, "away": 0},
        "ball": {"position": [500.0, 300.0], "velocity": [0.0, 0.0]},
        "goals": {"home": [0.0, 300.0], "away": [1000.0, 300.0]},
        "players": payload.players,
    }

    orchestrator = MatchOrchestrator(state, payload.scripts, tps=30, duracion=payload.duracion)
    controller = MatchController(orchestrator)

    active_matches[match_id] = {"orchestrator": orchestrator, "controller": controller}

    return {"message": f"Match {match_id} created and ready for connections"}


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
async def start_match(match_id: str) -> dict[str, str]:
    if match_id not in active_matches:
        raise HTTPException(status_code=404, detail="Match not found")

    orchestrator = active_matches[match_id]["orchestrator"]
    controller = active_matches[match_id]["controller"]

    # Tarea de fondo que corre el partido
    async def run_match_task() -> None:
        await orchestrator.run()

        # Cuando el while loop de run() termina, enviamos el evento final
        await controller.ws_manager.broadcast({"event": "match_end"})

        del active_matches[match_id]

    asyncio.create_task(run_match_task())
    return {"status": "Match started"}
