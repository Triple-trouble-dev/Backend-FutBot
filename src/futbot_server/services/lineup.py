from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from futbot_server.models.club import Club, Lineup, LineupPlayer
from futbot_server.models.enums import LineupRole
from futbot_server.models.player import Player
from futbot_server.models.user import User
from futbot_server.schemas.lineup import LineupResponse, LineupUpdate


def get_starting_position(team: str, order: int) -> list[float]:
    """
    Devuelve las coordenadas iniciales [X, Y] de un jugador
    basado en si es local/visitante y su orden (1, 2 o 3).
    Asume una cancha de 1000x600 donde el centro es [500, 300].
    """
    if team == "home":
        # Local: defiende la izquierda (X menor a 500)
        positions = {
            1: [150.0, 300.0],  # Más atrasado (ej. Arquero/Líbero)
            2: [350.0, 150.0],  # Medio arriba
            3: [350.0, 450.0],  # Medio abajo
        }
    else:
        # Visitante: defiende la derecha (X mayor a 500)
        positions = {
            1: [850.0, 300.0],
            2: [650.0, 150.0],
            3: [650.0, 450.0],
        }

    return positions.get(order, [500.0, 300.0])


async def update_club_lineup_service(
    club_id: str,
    data: LineupUpdate,
    db: AsyncSession,
    user: User,
) -> LineupResponse:
    if not club_id:
        raise NotFoundError(message="ID club no encontrado")

    if len(data.starters) != 3 or len(data.substitutes) != 3:
        raise ValidationError(message="Debe haber exactamente 3 titulares y 3 suplentes")

    if {s.order for s in data.starters} != {1, 2, 3}:
        raise ValidationError(message="El orden de los titulares debe ser 1, 2 y 3")

    # selectinload so it avoids lazy-loading issues in async SQLAlchemy
    query = select(Club).options(selectinload(Club.lineup)).where(Club.id == club_id)
    result = await db.execute(query)
    club = result.scalar_one_or_none()

    if not club:
        raise NotFoundError(message="Club no encontrado")

    if club.owner_id != user.id:
        raise ForbiddenError(message="El club no pertenece al usuario")

    starter_ids = [s.id for s in data.starters]
    all_player_ids = set(starter_ids + data.substitutes)  # set to know duplicated ids
    if len(all_player_ids) != 6:
        raise ConflictError(message="Los jugadores no pueden repetirse en la alineación")

    players_query = select(Player).where(
        Player.id.in_(all_player_ids),
        Player.club_id == club_id,
        Player.is_active,
    )
    players_result = await db.execute(players_query)
    existing_players = players_result.scalars().all()
    if len(existing_players) != 6:
        raise ConflictError(message="Uno o más jugadores no pertenecen a tu club o están inactivos")

    # get or create lineup if it wasnt done before
    if club.lineup is None:
        curr_lineup = Lineup(positions=data.formation)
        db.add(curr_lineup)
        await db.flush()
        club.lineup_id = curr_lineup.id
    else:
        curr_lineup = club.lineup
        curr_lineup.positions = data.formation

    # remove previous players in order to update them
    await db.execute(delete(LineupPlayer).where(LineupPlayer.lineup_id == curr_lineup.id))

    for starter in data.starters:
        db.add(
            LineupPlayer(
                lineup_id=curr_lineup.id,
                player_id=starter.id,
                role=LineupRole.STARTER,
                order=starter.order,
            )
        )

    for order, sub_id in enumerate(data.substitutes, start=1):
        db.add(
            LineupPlayer(
                lineup_id=curr_lineup.id,
                player_id=sub_id,
                role=LineupRole.SUBSTITUTE,
                order=order,
            )
        )

    await db.commit()

    return LineupResponse(
        formation=data.formation,
        starters=data.starters,
        substitutes=data.substitutes,
    )
