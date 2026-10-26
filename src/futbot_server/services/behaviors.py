import ast
import asyncio
import secrets
from types import CodeType
from typing import Any

from restricted.core import Restrictor
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.dependecies import (
    calculate_pagination,
    get_club_from_user,
)
from futbot_server.core.exceptions import ConflictError, ValidationError
from futbot_server.models.behavior import Behavior
from futbot_server.models.competition import Match
from futbot_server.models.enums import MatchStatus
from futbot_server.models.user import User
from futbot_server.schemas.behaviors import (
    BehaviorCreate,
    BehaviorResponseItem,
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

    # No necesitan Try porque el codigo de error sube solo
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
    await orchestrator.run()

    # Cuando el while loop de run() termina, enviamos el evento final
    await controller.ws_manager.broadcast({"event": "match_end"})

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

    orchestrator = MatchOrchestrator(state, scripts, tps=30, duracion=100)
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
