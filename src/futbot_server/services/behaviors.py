import ast
import asyncio
import secrets
from types import CodeType
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from restricted.core import Restrictor
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.dependecies import (
    calculate_pagination,
    currently_playing_a_match,
    get_club_for_owner,
    get_club_from_user,
)
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from futbot_server.models.behavior import Behavior, DTBehavior
from futbot_server.models.club import Club
from futbot_server.models.competition import Match
from futbot_server.models.enums import MatchStatus, OnboardingState
from futbot_server.models.player import Player
from futbot_server.models.user import User
from futbot_server.schemas.behaviors import (
    BehaviorCreate,
    BehaviorResponseItem,
    BehaviorUpdate,
    DTBehaviorResponse,
    PaginatedBehaviorResponse,
    PaginationMeta,
)
from futbot_server.services.sandbox.livematch import MatchController
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator

active_demos: dict[str, dict[str, Any]] = {}

# -----------------------------------
# AUXILIARES
# ---------- Validar codigo para nuevo comportamiento ---------------- #

SAFE_BUILTINS_WHITELIST = [
    "min",
    "max",
    "len",
    "abs",
    "round",
    "int",
    "float",
    "bool",
    "list",
    "dict",
    "set",
    "tuple",
]


class CheckNoLoop(ast.NodeVisitor):
    def visit_For(self, node: ast.For) -> None:
        raise SyntaxError(
            "No se permiten bucles dentro del código. El script se evalúa una vez por tick."
        )

    def visit_While(self, node: ast.While) -> None:
        raise SyntaxError(
            "No se permiten bucles dentro del código. El script se evalúa una vez por tick."
        )

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        raise SyntaxError(
            "No se permiten bucles dentro del código. El script se evalúa una vez por tick."
        )


# Usa restrictor que ejecuta codigo de python con restricciones
def _validate_behavior_code(code: str) -> CodeType:

    tree = ast.parse(code)
    CheckNoLoop().visit(tree)

    restrictor = Restrictor(whitelist=SAFE_BUILTINS_WHITELIST)

    try:
        validated_code = restrictor.restrict(code)
        compiled_code = compile(validated_code, "<bot_script>", "exec")
    except Exception:
        print("[Sandbox] Código no permitido en bot")

    # Devuelvo el codigo compilado para
    #   1. Que salten los errores de compilacion
    #   2. Reciclar la funcion en otros casos

    return compiled_code


# Deuda tecnica, las siguientes funciones auxiliares podrian usarse en los demas endpoints
# de behaviors tambien, y en cualquier otro lugar que corresponda


async def _get_behavior_from_behavior_id(
    db: AsyncSession, behavior_id: str, error_mesage: str
) -> Behavior:
    behavior_r = await db.execute(select(Behavior).where(Behavior.id == behavior_id))
    behavior = behavior_r.scalar_one_or_none()
    if behavior is None:
        raise NotFoundError(message=error_mesage)
    return behavior


async def _there_s_matchs_in_course(
    db: AsyncSession, user_club_id: str, error_message: str
) -> None:
    matchs_in_course = await db.execute(
        select(Match)
        .where(
            and_(
                or_(Match.home_club_id == user_club_id, Match.away_club_id == user_club_id),
                Match.status == MatchStatus.IN_PROGRESS,
            )
        )
        .limit(1)
    )
    if matchs_in_course.scalar_one_or_none() is not None:
        raise ConflictError(message=error_message)


async def _behavior_is_assigned(db: AsyncSession, behavior_id: str, error_message: str) -> None:
    result = await db.execute(select(Player.id).where(Player.behavior_id == behavior_id).limit(1))
    if result.scalar_one_or_none() is not None:
        raise ConflictError(message=error_message)


# fin auxiliares --------------------


async def create_behavior(db: AsyncSession, data: BehaviorCreate, current_user: User) -> Behavior:

    club = await get_club_from_user(db, current_user)

    # El club no debe tener partidos en curso (local o visitante)
    match_in_progress = await db.execute(
        select(Match.id)
        .where(
            or_(Match.home_club_id == club.id, Match.away_club_id == club.id),
            Match.status == MatchStatus.IN_PROGRESS,
        )
        .limit(1)  # Es para devolver al menos una fila, no traerme todo, que no hace falta
    )

    default = False

    if current_user.onboarding_status != OnboardingState.COMPLETED:
        default = True

    if match_in_progress.scalar_one_or_none() is not None:
        raise ConflictError("No se puede crear un comportamiento mientras hay un partido en curso")

    # Que no haya un comportamiento con ese nombre ya
    name_taken = await db.execute(
        select(Behavior.id).where(Behavior.club_id == club.id, Behavior.name == data.name)
    )

    if name_taken.scalar_one_or_none() is not None:
        raise ConflictError("Ya existe un comportamiento con ese nombre")

    # Validar el codigo
    try:
        _validate_behavior_code(data.code)
    except (SyntaxError, ValueError) as e:
        raise ValidationError(message=str(e)) from None

    # Crear y guardar la entidad
    new_Behavior = Behavior(
        club_id=club.id,
        name=data.name,
        code=data.code,
        club=club,
        default=default,
    )
    db.add(new_Behavior)

    # Por si se modifico algo luego de las validaciones (racecondition)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ConflictError("Ya existe un comportamiento con ese nombre") from None

    await db.refresh(new_Behavior)
    return new_Behavior


async def list_behaviors_service(
    db: AsyncSession,
    user: User,
    page: int = 1,
    page_size: int = 10,
    q: str | None = None,
) -> PaginatedBehaviorResponse:
    club = await get_club_from_user(db, user)

    safe_page = max(1, page)

    count_query = select(func.count(Behavior.id)).where(Behavior.club_id == club.id)
    items_query = select(Behavior).where(Behavior.club_id == club.id)

    # filter by name if search term (q) is provided
    if q and q.strip():
        search_filter = f"%{q.strip()}%"
        count_query = count_query.where(Behavior.name.ilike(search_filter))
        items_query = items_query.where(Behavior.name.ilike(search_filter))

    count_result = await db.execute(count_query)
    total_items = count_result.scalar_one()

    calc = calculate_pagination(safe_page, page_size, total_items)
    # apply ordering and pagination
    items_query = (
        items_query.order_by(Behavior.name.asc(), Behavior.id.asc())
        .offset(calc.offset)
        .limit(calc.page_size)
    )

    items_result = await db.execute(items_query)
    behaviors = items_result.scalars().all()

    items = [
        BehaviorResponseItem(
            id=str(b.id),
            name=b.name,
        )
        for b in behaviors
    ]

    meta = PaginationMeta(
        totalItems=total_items,
        itemCount=len(items),
        itemsPerPage=calc.page_size,
        totalPages=calc.total_pages,
        currentPage=safe_page,
    )

    return PaginatedBehaviorResponse(data=items, meta=meta)


# Tarea de fondo que corre la demo
async def run_demo_task(
    demo_id: str, orchestrator: MatchOrchestrator, controller: MatchController
) -> None:
    try:
        await orchestrator.run()
        await controller.ws_manager.broadcast({"event": "simulation_end"})
    finally:
        if demo_id in active_demos:
            del active_demos[demo_id]


async def create_demo_service(db: AsyncSession, behavior_id: str) -> str:
    from typing import Any

    behavior = await db.get(Behavior, behavior_id)

    if behavior is None:
        raise ValueError(f"No se encontró el comportamiento con ID {behavior_id}")

    player: dict[str, dict[str, Any]] = {
        "bot_home_1": {
            "team": "home",
            "position": [400.0, 300.0],
            "cooldown": 0,
            "pacss": {"speed": 60, "control": 60, "power": 60, "agility": 60, "strength": 60},
        }
    }

    code = behavior.code

    scripts: dict[str, str] = {"bot_home_1": code}

    state: dict[str, Any] = {
        "match_time": 0.0,
        "score": {"home": 0, "away": 0},
        "ball": {"position": [500.0, 300.0], "velocity": [0.0, 0.0]},
        "goals": {"home": [0.0, 300.0], "away": [1000.0, 300.0]},
        "players": player,
    }

    orchestrator = MatchOrchestrator(
        state, scripts, tps=30, duracion=100, con_pausas=False, dt_scripts=None
    )
    controller = MatchController(orchestrator)

    demo_id_str = secrets.token_urlsafe(12)

    active_demos[demo_id_str] = {"orchestrator": orchestrator, "controller": controller}

    return demo_id_str


async def demo_start_service(demo_id: str) -> dict[str, str]:
    if demo_id not in active_demos:
        return {"error": "demo not found"}

    orchestrator = active_demos[demo_id]["orchestrator"]
    controller = active_demos[demo_id]["controller"]

    asyncio.create_task(run_demo_task(demo_id, orchestrator, controller))
    return {"status": "Match started"}


async def demo_stream_service(websocket: WebSocket, demo_id: str) -> None:
    if demo_id not in active_demos:
        await websocket.accept()  # Aceptar el handshake HTTP primero
        await websocket.close(
            code=1008, reason="Match not found"
        )  # Y después el error, igual DEUDA
        return

    controller = active_demos[demo_id]["controller"]

    await controller.ws_manager.connect(websocket)

    # Iniciar la simulación una vez que el cliente está listo para escuchar
    # Solo lo iniciamos si la simulación aún no empezó (tick == 0)
    orchestrator = active_demos[demo_id]["orchestrator"]
    if orchestrator.tick_actual == 0:
        await demo_start_service(demo_id)

    try:
        while True:
            await websocket.receive_json()

    except WebSocketDisconnect:
        controller.ws_manager.disconnect(websocket)


async def update_behavior_service(
    db: AsyncSession,
    behavior_id: str,
    data: BehaviorUpdate,
    current_user: User,
) -> None:

    # El behavior existe
    behavior_r = await db.execute(select(Behavior).where(Behavior.id == behavior_id))
    behavior = behavior_r.scalar_one_or_none()
    if behavior is None:
        raise NotFoundError(message="El comportamiento que trata de editar no existe")

    if behavior.default:
        raise BadRequestError(message="No se puede editar un comportamiento default")

    # El usuario es dueño del behavior
    # Obtengo el club del behavior y comparo con el club del user
    user_club = await get_club_for_owner(db, behavior.club_id, current_user)

    # Al menos un campo
    if data.name is None and data.code is None:
        raise BadRequestError(message="Al menos uno de los campos debe ser no nulo")

    # No hay partido en curso
    playing_match = await currently_playing_a_match(db, user_club)

    if playing_match:
        raise ConflictError(message="No se pueden editar comportamientos con partidos en curso")

    # El comportamiento no esta asignado a ningun jugador
    behavior_is_assign = await db.execute(
        select(Player.id)
        .where(Player.behavior_id == behavior.id)
        .limit(1)  # Trae uno solo si hay, no todo
    )

    if behavior_is_assign.scalar_one_or_none() is not None:
        raise ConflictError(message="No se pueden editar comportamientos asignados")

    # Nombre no en uso
    if data.name is not None:
        name_taken = await db.execute(
            select(Behavior.id).where(
                and_(
                    Behavior.id != behavior.id,
                    Behavior.club_id == user_club.id,
                    Behavior.name == data.name,
                )
            )
        )
        if name_taken.scalar_one_or_none() is not None:
            raise ConflictError("Ya existe un comportamiento con ese nombre")

    # Codigo valido
    if data.code is not None:
        try:
            _validate_behavior_code(data.code)
        except (SyntaxError, ValueError) as e:
            raise ValidationError(message=str(e)) from None

    # Guardo al final por comodidad para los tests
    if data.name is not None:
        behavior.name = data.name
    if data.code is not None:
        behavior.code = data.code

    # Persistir (y manejo de racecondition)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ConflictError("No se pudo persistir el nuevo comportamiento") from None


# Deuda tecnica: modificar en la API.md
# 409 (Nombre repetido, usuario en partido activo, comportamiento asignado)


async def delete_behavior_service(db: AsyncSession, behavior_id: str, current_user: User) -> None:

    # El comportamiento existe (404)
    behavior = await _get_behavior_from_behavior_id(
        db, behavior_id, "El comportamiento que trata de eliminar no existe"
    )

    if behavior.default:
        raise BadRequestError(message="No se puede editar un comportamiento default")

    # El usuario es dueño del comportamiento
    user_club = await get_club_for_owner(db, behavior.club_id, current_user)

    # No hay partido en curso (409)
    await _there_s_matchs_in_course(
        db, user_club.id, "No se pueden eliminar comportamientos con partidos en curso"
    )

    # El comportamiento no esta asignado a ningun jugador (409)
    await _behavior_is_assigned(db, behavior_id, "No se pueden eliminar comportamientos asignados")

    # Eliminar
    await db.delete(behavior)
    await db.commit()

    # Deuda tecnica: puede crearse una race condition aca, si entre los
    # checkeos y el commit se asigna el behavior por ejemplo, hay varios archivos
    # con este mismo problema, habria que crear un ticket para resolver
    # race conditions en general
    # Idea de solucion: (por ejemplo with_for_update() al buscar el behavior)


async def get_dt_behavior_service(
    db: AsyncSession,
    current_user: User,
) -> DTBehaviorResponse:
    club_r = await db.execute(select(Club).where(Club.owner_id == current_user.id))
    club = club_r.scalar_one_or_none()

    if club is None:
        raise NotFoundError(message="El usuario no tiene un club")

    dt_behavior_r = await db.execute(select(DTBehavior).where(DTBehavior.club_id == club.id))
    dt_behavior = dt_behavior_r.scalar_one_or_none()

    if dt_behavior is None:
        data = BehaviorUpdate(code="pass")
        await update_dt_behavior_service(db=db, data=data, current_user=current_user)

        return DTBehaviorResponse(club_id=club.id, code=data.code)

    else:
        return DTBehaviorResponse.model_validate(dt_behavior)


async def update_dt_behavior_service(
    db: AsyncSession,
    data: BehaviorUpdate,
    current_user: User,
) -> None:
    club_r = await db.execute(select(Club).where(Club.owner_id == current_user.id))
    club = club_r.scalar_one_or_none()

    if club is None:
        raise NotFoundError(message="El usuario no tiene un club")

    dt_behavior_r = await db.execute(select(DTBehavior).where(DTBehavior.club_id == club.id))
    dt_behavior = dt_behavior_r.scalar_one_or_none()

    if data.code is not None:
        try:
            _validate_behavior_code(data.code)
        except (SyntaxError, ValueError) as e:
            raise ValidationError(message=str(e)) from None

    else:
        raise BadRequestError(message="El campo de codigo no puede ser nulo")

    if dt_behavior is None:
        new_DTBehavior = DTBehavior(
            club_id=club.id,
            code=data.code,
            club=club,
        )
        db.add(new_DTBehavior)

    else:
        dt_behavior.code = data.code

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ConflictError("No se pudo persistir el nuevo comportamiento") from None


async def get_behavior_by_name_internal(
    db: AsyncSession, club_id: str, name: str
) -> Behavior | None:
    """Busca un comportamiento por su nombre dentro de un club específico."""
    stmt = select(Behavior).where(and_(Behavior.club_id == club_id, Behavior.name == name))
    result = await db.execute(stmt)
    return result.scalar_one_or_none()
