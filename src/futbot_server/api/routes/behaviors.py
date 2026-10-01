from fastapi import APIRouter, Depends, Query

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import ForbiddenError, NotFoundError
from futbot_server.models import Club
from futbot_server.models.behavior import Behavior
from futbot_server.models.user import User
from futbot_server.schemas.behaviors import (
    BehaviorCreate,
    BehaviorResponse,
    PaginatedBehaviorResponse,
)
from futbot_server.services.behaviors import create_behavior, list_behaviors_service

router = APIRouter(prefix="/behaviors", tags=["Comportamientos"])


@router.get("", response_model=PaginatedBehaviorResponse, status_code=200)
async def list_behaviors(
    db: DbSessionDep,
    q: str | None = None,
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=10, ge=1, le=100),
    page_size: int | None = Query(default=None, ge=1, le=100),
    current_user: User = Depends(get_current_user),
) -> PaginatedBehaviorResponse:
    effective_page_size = page_size if page_size is not None else pageSize
    return await list_behaviors_service(
        db=db,
        page=page,
        page_size=effective_page_size,
        q=q,
        user=current_user,
    )


@router.post("", response_model=BehaviorResponse, status_code=201)
async def create_behavior_endpoint(
    club_id: str,  # Cambiado de 'id' a 'club_id' para igualar al servicio
    data: BehaviorCreate,
    db: DbSessionDep,
    current_user: User = Depends(get_current_user),
) -> BehaviorResponse:
    # Se pasa club_id al servicio
    behavior = await create_behavior(db, data, club_id, current_user)
    return BehaviorResponse.model_validate(behavior)


@router.get("/{behavior_id}", response_model=BehaviorResponse)
async def get_behavior(
    behavior_id: str, db: DbSessionDep, current_user: User = Depends(get_current_user)
) -> BehaviorResponse:
    behavior = await db.get(Behavior, behavior_id)
    if not behavior:
        raise NotFoundError(message="El comportamiento no existe")

    # SOLUCIÓN: Buscamos el club al que pertenece el comportamiento para validar al dueño
    club = await db.get(Club, behavior.club_id)
    if not club or club.owner_id != current_user.id:
        raise ForbiddenError(message="No tienes permiso para ver este comportamiento")

    return BehaviorResponse.model_validate(behavior)
