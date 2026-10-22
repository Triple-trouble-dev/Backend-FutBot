from fastapi import APIRouter, Depends, WebSocket

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.models.user import User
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
    current_user: User = Depends(get_current_user),
) -> None:
    await match_stream_service(websocket, match_id, db, current_user)


# Endpoint para disparar el inicio del partido
@router.post("/{match_id}/start")
async def start_match(match_id: str, db: DbSessionDep) -> dict[str, str]:
    return await match_start_service(match_id=match_id, db=db)


@router.get("/{match_id}", response_model=MatchGetPayload, status_code=200)
async def get_match_endpoint(match_id: str, db: DbSessionDep) -> MatchGetPayload:
    match = await get_match_service(db, match_id)
    return match
