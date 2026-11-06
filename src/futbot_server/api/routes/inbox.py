from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status
from fastapi.websockets import WebSocketState

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import UnauthorizedError
from futbot_server.core.websockets import ws_manager
from futbot_server.models.enums import RequestStatus
from futbot_server.models.user import User
from futbot_server.schemas.inbox import PaginatedInboxResponse
from futbot_server.services.inbox import list_inbox_service

router = APIRouter(prefix="/inbox", tags=["Inbox"])


@router.get("", response_model=PaginatedInboxResponse, status_code=status.HTTP_200_OK)
async def list_inbox(
    db: DbSessionDep,
    status: RequestStatus | None = None,
    page: int | None = None,
    pageSize: int | None = 10,
    current_user: User = Depends(get_current_user),
) -> PaginatedInboxResponse:
    return await list_inbox_service(
        db=db,
        status=status,
        page=page,
        pageSize=pageSize,
        user=current_user,
    )


@router.websocket("/ws")
async def inbox_websocket(websocket: WebSocket, db: DbSessionDep) -> None:
    await websocket.accept()

    try:
        data = await websocket.receive_json()

        if data.get("action") != "authenticate" or not data.get("token"):
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION, reason="Falta token o acción de autenticación"
            )
            return

        try:
            current_user = await get_current_user(token=data["token"], db=db)
        except UnauthorizedError:
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION, reason="Token inválido o expirado"
            )
            return

    except Exception:
        if websocket.client_state == WebSocketState.CONNECTED:
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION, reason="Formato de mensaje inválido"
            )
        return

    await ws_manager.connect(websocket, current_user.id)

    try:
        while True:
            await websocket.receive_text()

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        # Usamos tu función de desconexión
        ws_manager.disconnect(websocket, current_user.id)
