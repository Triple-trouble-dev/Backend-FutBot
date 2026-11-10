from fastapi import APIRouter, WebSocket, status
from fastapi.websockets import WebSocketState

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import UnauthorizedError
from futbot_server.schemas.match import MatchCreatePayload, MatchGetPayload
from futbot_server.services.match import (
    create_match_service,
    get_match_service,
    match_start_service,
    match_stream_service,
)

router = APIRouter(prefix="/matches", tags=["Partidos"])


@router.post("/create", status_code=201)
async def create_match(payload: MatchCreatePayload, db: DbSessionDep) -> dict[str, str]:

    match_id_str = await create_match_service(payload=payload, db=db)

    return {"id": match_id_str, "message": "Match created and ready for connections"}


@router.websocket("/{match_id}/ws/watch")
async def match_stream(
    websocket: WebSocket,
    match_id: str,
    db: DbSessionDep,
) -> None:
    await websocket.accept()

    try:
        # Esperar el primer mensaje JSON
        data = await websocket.receive_json()

        if data.get("action") != "authenticate" or not data.get("token"):
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION, reason="Falta token o acción de autenticación"
            )
            return

        # Validar usando get_current_user
        try:
            current_user = await get_current_user(token=data["token"], db=db)
        except UnauthorizedError:
            # Capturamos la excepción HTTP para transformarla en un cierre WS
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION, reason="Token inválido o expirado"
            )
            return

    except Exception:
        # Maneja JSON malformado o desconexiones tempranas
        if websocket.client_state == WebSocketState.CONNECTED:
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION, reason="Formato de mensaje inválido"
            )
        return

    # 4. Si es válido, iniciar el servicio
    await match_stream_service(websocket, match_id, db, current_user)


# Endpoint para disparar el inicio del partido
@router.post("/{match_id}/start")
async def start_match(match_id: str, db: DbSessionDep) -> dict[str, str]:
    return await match_start_service(match_id=match_id, db=db)


@router.get("/{match_id}", response_model=MatchGetPayload, status_code=200)
async def get_match_endpoint(match_id: str, db: DbSessionDep) -> MatchGetPayload:
    match = await get_match_service(db, match_id)
    return match
