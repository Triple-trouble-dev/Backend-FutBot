from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.club import Club, Player
from futbot_server.models.user import User
from futbot_server.schemas.players import PacssSchema, PlayerResponse


def _to_player_response(player: Player, is_owner: bool) -> PlayerResponse:
    return PlayerResponse(
        id=player.id,
        name=player.name,
        number=player.number,
        pacss=PacssSchema(
            power=player.power,
            agility=player.agility,
            control=player.control,
            speed=player.speed,
            strength=player.strength,
        ),
        behavior_id=player.behavior_id if is_owner else None,
    )


async def list_club_players_service(
    db: AsyncSession,
    club_id: str,
    user: User,
    q: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> list[PlayerResponse]:
    club = await db.get(Club, club_id)
    if club is None:
        raise NotFoundError(message="Club no encontrado")

    is_owner = club.owner_id == user.id

    # is_active=False es la baja lógica de DELETE /players/{id}: no se devuelven
    query = select(Player).where(Player.club_id == club_id, Player.is_active)

    if q and q.strip():
        query = query.where(Player.name.ilike(f"%{q.strip()}%"))

    query = (
        query.order_by(Player.number.asc(), Player.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )

    result = await db.execute(query)
    players = result.scalars().all()

    return [_to_player_response(p, is_owner) for p in players]
