from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import ForbiddenError, NotFoundError
from futbot_server.models.behavior import Behavior
from futbot_server.models.club import Club
from futbot_server.models.player import Player
from futbot_server.models.user import User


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
