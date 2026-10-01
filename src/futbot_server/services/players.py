import math

from fastapi._compat.v2 import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.club import Club, Player
from futbot_server.models.user import User
from futbot_server.schemas.players import (
    PacssSchema,
    PlayerListResponse,
    PlayerResponse,
)


# player objeto --> player response (json)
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
    page: int | None = None,
    page_size: int = 10,
) -> PlayerListResponse:
    if page is not None and page < 1:
        raise ValidationError

    if page_size < 1 or page_size > 100:
        raise ValidationError

    club = await db.get(Club, club_id)
    if club is None:
        raise NotFoundError(message="Club no encontrado")

    is_owner = club.owner_id == user.id

    query = select(Player).where(Player.club_id == club_id, Player.is_active)

    # Si q tiene un valor agrego filtro por nombre
    if q and q.strip():  # strip elimina espacios, if q es para ver si q tiene valor
        # ilike busca el texto sin distinguir mayúsculas de minúsculas.
        # % ualquier cantidad de caracteres antes o después
        query = query.where(Player.name.ilike(f"%{q.strip()}%"))

    query = query.order_by(Player.number.asc(), Player.id.asc())

    # Si no pasa page no quiere paginar
    total_pages = 1

    if page is not None:
        # Calculo paginas totales
        count_query = select(func.count()).select_from(query.subquery())
        count_result = await db.execute(count_query)
        total = count_result.scalar_one()
        total_pages = math.ceil(total / page_size)

        # Restrinjo cantidad a devolver
        query = query.offset((page - 1) * page_size).limit(page_size)

    result = await db.execute(query)

    # Players --> lista
    players = result.scalars().all()

    # Player --> PlayerResponse.
    # Pasa is_owner para decidir si se incluye behavior_id.
    return PlayerListResponse(
        players=[_to_player_response(p, is_owner) for p in players],
        totalPages=total_pages,
    )


async def get_player_service(
    db: AsyncSession,
    player_id: str,
    user: User,
) -> PlayerResponse:
    player = await db.get(Player, player_id)

    # Un jugador dado de baja (is_active=False) se trata como inexistente
    if player is None or not player.is_active:
        raise NotFoundError(message="Jugador no encontrado")

    club = await db.get(Club, player.club_id)
    is_owner = club is not None and club.owner_id == user.id

    return _to_player_response(player, is_owner)
