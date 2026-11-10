from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.dependecies import calculate_pagination
from futbot_server.core.exceptions import ForbiddenError, NotFoundError
from futbot_server.models.behavior import Behavior
from futbot_server.models.club import Club
from futbot_server.models.player import Player
from futbot_server.models.user import User
from futbot_server.schemas.players import PlayerResponse, PlayerSearchResponse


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


async def get_players_by_id_internal(db: AsyncSession, player_id: str) -> Player:
    """
    Uso interno (motor del partido). No requiere validación de usuario
    y carga el behavior automáticamente.
    """
    stmt = select(Player).options(selectinload(Player.behavior)).where(Player.id == player_id)
    result = await db.execute(stmt)
    player = result.scalar_one_or_none()

    if player is None:
        raise NotFoundError(message="No existe el jugador suplente")

    return player


# devolver players por club
async def list_players_club(
    db: AsyncSession,
    club_id: str,
    page: int | None = 1,
    page_size: int | None = 10,
    q: str | None = None,
    user: User | None = None,
) -> PlayerSearchResponse:
    club = await db.get(Club, club_id)
    if not club:
        raise NotFoundError("El club especificado no existe.")

    if user and club.owner_id != user.id:
        raise ForbiddenError("No tienes acceso a los jugadores de este club.")

    # Extraer todos los jugadores del club
    stmt = (
        select(Player).where(Player.club_id == club_id).order_by(Player.name.asc(), Player.id.asc())
    )
    result = await db.execute(stmt)
    players = result.scalars().all()

    # Filtrado en memoria
    if q:
        filtered_players = []
        for p in players:
            if q.lower() in p.name.lower():
                filtered_players.append(p)
        players = filtered_players

    total_items = len(players)

    pagination_data = calculate_pagination(page, page_size, total_items)
    paginated = players[pagination_data.offset : pagination_data.offset + pagination_data.page_size]
    tot_pages = pagination_data.total_pages
    items = [PlayerResponse.model_validate(p) for p in paginated]

    return PlayerSearchResponse(items=items, total_pages=tot_pages)
