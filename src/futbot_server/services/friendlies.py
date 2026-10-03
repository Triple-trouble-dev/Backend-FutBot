from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from futbot_server.models.club import Club, Lineup, LineupPlayer
from futbot_server.models.enums import FriendlyStatus, LineupRole
from futbot_server.models.player import Player
from futbot_server.models.social import FriendlyInvite
from futbot_server.models.user import User
from futbot_server.schemas.friendlies import (
    FriendlyCreateRequest,
    FriendlyCreateResponse,
    LineupInput,
    ResolveFriendlyRequest,
    ResolveFriendlyResponse,
)


async def create_friendly_service(
    db: AsyncSession,
    data: FriendlyCreateRequest,
    user: User,
) -> FriendlyCreateResponse:
    if user.id == data.opponent_id:
        raise BadRequestError(message="El usuario no puede invitarse a si mismo")

    opponent = await db.get(User, data.opponent_id)
    if opponent is None:
        raise NotFoundError(message="El oponente no existe")

    club_query = select(Club).where(Club.owner_id == user.id)
    user_club = (await db.execute(club_query)).scalar_one_or_none()
    if user_club is None:
        raise NotFoundError(message="El usuario no tiene club")

    opp_club_query = select(Club).where(Club.owner_id == data.opponent_id)
    opponent_club = (await db.execute(opp_club_query)).scalar_one_or_none()
    if opponent_club is None:
        raise NotFoundError(message="El oponente no tiene un club")

    # verify there isnt another invitation pending between both users
    existing_invites_query = select(FriendlyInvite).where(
        FriendlyInvite.status == FriendlyStatus.PENDING,
        or_(
            and_(
                FriendlyInvite.sender_id == user.id,
                FriendlyInvite.opponent_id == data.opponent_id,
            ),
            and_(
                FriendlyInvite.sender_id == data.opponent_id,
                FriendlyInvite.opponent_id == user.id,
            ),
        ),
    )
    existing_invite = (await db.execute(existing_invites_query)).scalar_one_or_none()
    if existing_invite is not None:
        raise ConflictError(message="Ya existe un amistoso pendiente con este usuario")

    if len(data.lineup.starters) != 3 or len(data.lineup.substitutes) != 3:
        raise ValidationError(
            message="La alineación debe tener exactamente 3 titulares y 3 suplentes"
        )

    if {s.order for s in data.lineup.starters} != {1, 2, 3}:
        raise ValidationError(message="El orden de los titulares debe ser 1, 2 y 3")

    starter_ids = [s.id for s in data.lineup.starters]
    all_player_ids = set(starter_ids + data.lineup.substitutes)
    if len(all_player_ids) != 6:
        raise ValidationError(message="Los jugadores no pueden repetirse en la alineación")

    players_query = select(Player).where(
        Player.id.in_(all_player_ids),
        Player.club_id == user_club.id,
        Player.is_active,
    )
    players = (await db.execute(players_query)).scalars().all()

    if len(players) != 6:
        raise ValidationError(
            message="Uno o más jugadores no pertenecen a tu club o están inactivos"
        )

    for player in players:
        if player.behavior_id is None:
            raise ValidationError(
                message=f"El jugador '{player.name}' no tiene un comportamiento asignado"
            )

    lineup = Lineup(positions=data.lineup.formation)
    db.add(lineup)
    await db.flush()

    for starter in data.lineup.starters:
        db.add(
            LineupPlayer(
                lineup_id=lineup.id,
                player_id=starter.id,
                role=LineupRole.STARTER,
                order=starter.order,
            )
        )

    for order, sub_id in enumerate(data.lineup.substitutes, start=1):
        db.add(
            LineupPlayer(
                lineup_id=lineup.id,
                player_id=sub_id,
                role=LineupRole.SUBSTITUTE,
                order=order,
            )
        )

    invite = FriendlyInvite(
        sender_id=user.id,
        opponent_id=data.opponent_id,
        status=FriendlyStatus.PENDING,
        sender_lineup_id=lineup.id,
    )
    db.add(invite)

    await db.commit()
    await db.refresh(invite)

    return FriendlyCreateResponse(
        id=str(invite.id),
        sender_id=invite.sender_id,
        opponent_id=invite.opponent_id,
        status=invite.status,
        sender_lineup_id=invite.sender_lineup_id,
        created_at=invite.created_at,
    )


# ------------------------------------------
# Aceptar-rechazar amistoso ----------------
# ------------------------------------------
async def get_friendly_invite(db: AsyncSession, invite_id: str, user: User) -> FriendlyInvite:
    invite = await db.get(FriendlyInvite, invite_id)

    if invite is None:
        raise NotFoundError("El amistoso no existe")

    if invite.opponent_id != user.id:
        raise ForbiddenError("El usuario no es el oponente del amistoso")

    if invite.status != FriendlyStatus.PENDING:
        raise ConflictError("El amistoso ya fue resuelto")

    return invite


async def get_club(db: AsyncSession, user_id: str) -> Club:
    club_query = select(Club).where(Club.owner_id == user_id)
    club = (await db.execute(club_query)).scalar_one_or_none()

    if club is None:
        raise NotFoundError("El usuario no tiene club")

    return club


async def validate_lineup(db: AsyncSession, lineup: LineupInput, club: Club) -> None:
    if not lineup.starters:
        raise ValidationError("La alineación necesita al menos un titular")

    all_ids_players = [s.id for s in lineup.starters] + lineup.substitutes

    # con set los duplicados desaparecen
    # no deberia pasar pero por si las moscas
    if len(all_ids_players) != len(set(all_ids_players)):
        raise ValidationError("Hay jugadores repetidos en la alineación")

    result = await db.execute(
        select(Player).where(Player.id.in_(all_ids_players), Player.is_active)
    )
    players = result.scalars().all()

    if len(players) != len(all_ids_players):
        raise ValidationError("Algunos jugadores de la alineación no existen")

    for player in players:
        if player.club_id != club.id:
            raise ValidationError("Todos los jugadores deben ser de tu club")
        if player.behavior_id is None:
            raise ValidationError("Todos los jugadores deben tener un comportamiento asignado")


# ------
async def resolve_friendly(
    db: AsyncSession,
    invite_id: str,
    data: ResolveFriendlyRequest,
    current_user: User,
) -> ResolveFriendlyResponse:
    invite = await get_friendly_invite(db, invite_id, current_user)

    if data.status == "accepted":
        if data.lineup is None:
            raise ValidationError("Se requiere lineup cuando se acepta el amistoso")

        club = await get_club(db, current_user.id)
        await validate_lineup(db, data.lineup, club)

        invite.status = FriendlyStatus.ACCEPTED
    else:
        invite.status = FriendlyStatus.REJECTED

    await db.commit()
    await db.refresh(invite)
    friendly_response = ResolveFriendlyResponse(
        id=invite.id,
        status=invite.status,
        sender_id=invite.sender_id,
        opponent_id=invite.opponent_id,
    )

    return friendly_response
