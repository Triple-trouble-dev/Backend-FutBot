import math

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import ForbiddenError, NotFoundError
from futbot_server.models.behavior import Behavior
from futbot_server.models.club import Club
from futbot_server.models.player import Player
from futbot_server.models.user import User
from futbot_server.schemas.players import PaginatedPlayerResponse, PaginationMeta, PlayerResponse


async def get_player_for_owner(db: AsyncSession, player_id: str, current_user: User) -> Player:
    player = await db.get(Player, player_id)
    if player is None:
        raise NotFoundError("No existe el jugador")

    club = await db.get(Club, player.club_id)
    # Problema grave si este if en algun momento entra
    if club is None:
        raise NotFoundError("Club no encontrado")

    if current_user.id != club.owner_id:
        raise ForbiddenError("No es el dueño del club")

    return player


# player actualizado
async def update_behavior(
    behavior_id: str, db: AsyncSession, player_id: str, current_user: User
) -> Player:
    behavior_change_player = await get_player_for_owner(db, player_id, current_user)

    behavior_change = await db.get(Behavior, behavior_id)
    if behavior_change is None:
        raise NotFoundError("No existe el comportamiento")

    if behavior_change.club_id != behavior_change_player.club_id:
        raise NotFoundError("El comportamiento no pertenece al club")

    behavior_change_player.behavior_id = behavior_id
    await db.commit()
    return behavior_change_player


# devolver player por id
async def get_players_by_id(db: AsyncSession, player_id: str, current_user: User) -> Player:
    player = await db.get(Player, player_id)
    if player is None:
        raise NotFoundError(message="No existe el jugador")

    club = await db.get(Club, player.club_id)
    if not club or club.owner_id != current_user.id:
        raise ForbiddenError(message="No tienes permiso para ver este jugador")

    return player


# devolver players por club
async def list_players_club(
    db: AsyncSession,
    club_id: str,
    page: int = 1,
    page_size: int = 10,
    q: str | None = None,
    user: User | None = None,
) -> PaginatedPlayerResponse:
    club = await db.get(Club, club_id)
    if not club:
        raise NotFoundError("El club especificado no existe.")

    if user and club.owner_id != user.id:
        raise ForbiddenError("No tienes acceso a los jugadores de este club.")

    safe_page = max(1, page)
    safe_page_size = max(1, page_size)

    # Iniciamos las queries base filtrando por el club_id
    count_query = select(func.count(Player.id)).where(Player.club_id == club_id)
    items_query = select(Player).where(Player.club_id == club_id)

    if q and q.strip():
        search_filter = f"%{q.strip()}%"
        count_query = count_query.where(Player.name.ilike(search_filter))
        items_query = items_query.where(Player.name.ilike(search_filter))

    count_result = await db.execute(count_query)
    total_items = count_result.scalar_one()

    # calculate total pages
    total_pages = math.ceil(total_items / safe_page_size) if total_items > 0 else 0
    offset = (safe_page - 1) * safe_page_size

    # apply ordering and pagination
    items_query = (
        items_query.order_by(Player.name.asc(), Player.id.asc())
        .offset(offset)
        .limit(safe_page_size)
    )

    items_result = await db.execute(items_query)
    players = items_result.scalars().all()

    # Mapeo automático gracias a ConfigDict(from_attributes=True) en PlayerResponse
    items = [PlayerResponse.model_validate(p) for p in players]

    meta = PaginationMeta(
        totalItems=total_items,
        itemCount=len(items),
        itemsPerPage=safe_page_size,
        totalPages=total_pages,
        currentPage=safe_page,
    )

    return PaginatedPlayerResponse(data=items, meta=meta)
