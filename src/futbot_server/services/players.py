import math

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
    club_id: str,  # ID del club cuyos jugadores queremos obtener
    user: User,  # Usuario que está haciendo la petición
    q: str | None = None,  # Texto opcional para buscar jugadores por nombre
    page: int = 1,  # Número de página que queremos obtener
    page_size: int = 50,  # Cantidad máxima de jugadores por página
) -> PlayerListResponse:
    # Busca en la base de datos el Club cuyo ID sea club_id.
    club = await db.get(Club, club_id)

    # Si no existe un club con ese ID, se lanza un error de "no encontrado".
    if club is None:
        raise NotFoundError(message="Club no encontrado")

    # Compara el dueño del club con el usuario que hizo la petición.
    is_owner = club.owner_id == user.id

    # Creo una consulta para obtener jugadores:
    query = select(Player).where(Player.club_id == club_id, Player.is_active)

    # Si q tiene un valor agrego filtro por nombre
    if q and q.strip():  # strip elimina espacios, if q es para ver si q tiene valor
        # ilike busca el texto sin distinguir mayúsculas de minúsculas.
        # % ualquier cantidad de caracteres antes o después
        query = query.where(Player.name.ilike(f"%{q.strip()}%"))

    # cuántos jugadores cumplen los filtros.
    count_query = select(func.count()).select_from(query.subquery())
    count_result = await db.execute(count_query)
    total = count_result.scalar_one()

    # cantidad total de páginas.
    total_pages = math.ceil(total / page_size)

    # Termino de configurar la consulta:
    query = (
        # Ordeno primero por número de jugador de menor a mayor. luego ID
        query.order_by(Player.number.asc(), Player.id.asc())
        # Calculo offset de paginas (salteo)
        .offset((page - 1) * page_size)
        # Limito la cantidad de jugadores devueltos al tamaño de página.
        .limit(page_size)
    )

    # Ejecutar la consulta en la base de datos.
    result = await db.execute(query)

    # Obtener los objetos Player del resultado y convertir a lista.
    players = result.scalars().all()

    # Convertimos cada Player del modelo en un PlayerResponse.
    # También pasamos is_owner para decidir si se incluye behavior_id.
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
