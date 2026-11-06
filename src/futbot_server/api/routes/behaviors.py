from fastapi import APIRouter, Depends, Query, WebSocket

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_club_for_owner, get_current_user
from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.behavior import Behavior
from futbot_server.models.user import User
from futbot_server.schemas.behaviors import (
    BehaviorCreate,
    BehaviorResponse,
    BehaviorUpdate,
    DTBehaviorResponse,
    PaginatedBehaviorResponse,
)
from futbot_server.services.behaviors import (
    create_behavior,
    create_demo_service,
    delete_behavior_service,
    demo_stream_service,
    get_dt_behavior_service,
    list_behaviors_service,
    update_behavior_service,
    update_dt_behavior_service,
)

router = APIRouter(prefix="/behaviors", tags=["Comportamientos"])


@router.get("", response_model=PaginatedBehaviorResponse, status_code=200)
async def list_behaviors(
    db: DbSessionDep,
    q: str | None = None,
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=10, ge=1, le=100),
    current_user: User = Depends(get_current_user),
) -> PaginatedBehaviorResponse:
    behaviors = await list_behaviors_service(
        db=db,
        page=page,
        page_size=pageSize,
        q=q,
        user=current_user,
    )
    return behaviors


@router.post("", response_model=BehaviorResponse, status_code=201)
async def create_behavior_endpoint(
    data: BehaviorCreate,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> BehaviorResponse:
    behavior = await create_behavior(db, data, current_user)
    return BehaviorResponse.model_validate(behavior)


@router.get("/dt", response_model=DTBehaviorResponse)
async def get_dt_behavior(
    db: DbSessionDep, current_user: User = Depends(get_current_user)
) -> DTBehaviorResponse:
    DTbehavior = await get_dt_behavior_service(db, current_user)

    return DTBehaviorResponse.model_validate(DTbehavior)


@router.patch("/dt", status_code=200)
async def patch_dt_behavior(
    data: BehaviorUpdate,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> None:
    await update_dt_behavior_service(db, data, current_user)


@router.get("/{behavior_id}", response_model=BehaviorResponse)
async def get_behavior(
    behavior_id: str, db: DbSessionDep, current_user: User = Depends(get_current_user)
) -> BehaviorResponse:
    behavior = await db.get(Behavior, behavior_id)
    if not behavior:
        raise NotFoundError(message="El comportamiento no existe")

    await get_club_for_owner(db=db, club_id=behavior.club_id, current_user=current_user)

    return BehaviorResponse.model_validate(behavior)


# No se devuelve nada, pero es modificable de ser necesario
# puedo devolver un response_model = BehaviorResponse
@router.patch("/{id}", status_code=200)
async def patch_behavior(
    id: str,
    data: BehaviorUpdate,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> None:
    await update_behavior_service(db, id, data, current_user)


@router.websocket("/{demo_id}/ws/watch")
async def match_stream(websocket: WebSocket, demo_id: str) -> None:
    await demo_stream_service(websocket, demo_id)


@router.post(
    "/{behavior_id}/simulate",
)
async def simulate_behavior(
    behavior_id: str, db: DbSessionDep, current_user: User = Depends(get_current_user)
) -> dict[str, str]:
    behavior = await db.get(Behavior, behavior_id)
    if not behavior:
        raise NotFoundError(message="El comportamiento no existe")

    await get_club_for_owner(db=db, club_id=behavior.club_id, current_user=current_user)

    demo_id_str = await create_demo_service(db=db, behavior_id=behavior_id)

    return {"id": demo_id_str, "message": "Match created and ready for connections"}


@router.delete("/{id}", status_code=200)
async def delete_behavior(
    id: str,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> None:
    await delete_behavior_service(
        db=db,
        behavior_id=id,
        current_user=current_user,
    )
