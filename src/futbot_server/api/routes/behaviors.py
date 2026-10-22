from fastapi import APIRouter, Depends, Query

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_club_for_owner, get_current_user
from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.behavior import Behavior
from futbot_server.models.user import User
from futbot_server.schemas.behaviors import (
    BehaviorCreate,
    BehaviorResponse,
    PaginatedBehaviorResponse,
)
from futbot_server.services.behaviors import (
    create_behavior,
    list_behaviors_service,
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


# PATCH /behaviors/{id}
# Descripción: Edita el código o nombre de
# un comportamiento (actualización parcial).
# Input: {"name": "str", "code": "str"}
# (Al menos uno de los dos campos es
# requerido, pero ambos son opcionales
# individualmente)
# Output: 200 (OK) | 400 (Bad Request) |
# 401 (No autorizado) | 403 (No es el dueño)
# | 404 (No encontrado) | 409 (Nombre
# repetido o usuario en partido activo)
# | 422 (Datos inválidos)
