import math

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from futbot_server.models.club import Club, Lineup, LineupPlayer
from futbot_server.models.competition import Match
from futbot_server.models.enums import FriendlyStatus, LineupRole
from futbot_server.models.player import Player
from futbot_server.models.social import FriendlyInvite
from futbot_server.models.user import User
from futbot_server.schemas.friendlies import (
    FriendlyCreateRequest,
    FriendlyCreateResponse,
    FriendlyListDirection,
    FriendlyListFilter,
    FriendlyListItem,
    FriendlyListResponse,
    FriendlyOpponentClub,
    FriendlyResult,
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


# Historial de amistosos del usuario, BD: FriendlyInvite
async def friendly_list_service(
    db: AsyncSession,
    status: FriendlyListFilter | None,
    page: int | None,
    pageSize: int | None,
    user: User,
    direction: FriendlyListDirection | None,
) -> FriendlyListResponse:
    # Paginas validas
    if page is not None and page < 1:
        raise BadRequestError(message="page debe ser mayor o igual a 1")
    if pageSize is not None and pageSize < 1:
        raise BadRequestError(message="pageSize debe ser mayor o igual a 1")

    # lista filter para traerme las invitaciones que me pertenecen
    filters = [or_(FriendlyInvite.sender_id == user.id, FriendlyInvite.opponent_id == user.id)]

    # Si status no es None clasificar por status
    if status is not None:
        filters.append(FriendlyInvite.status == status)

    # filtro segun el club sea sender o reciber
    if direction is not None:
        if direction == FriendlyListDirection.SENT:
            filters.append(FriendlyInvite.sender_id == user.id)
        elif direction == FriendlyListDirection.RECEIVED:
            filters.append(FriendlyInvite.opponent_id == user.id)

    # Consulta a la base de datos
    stmt = (
        select(FriendlyInvite)
        .where(*filters)
        .order_by(FriendlyInvite.created_at.desc(), FriendlyInvite.id.desc())
    )

    # Conteo y total_pages
    count = select(func.count()).select_from(FriendlyInvite).where(*filters)
    total_items = (await db.execute(count)).scalar_one()
    if page is not None:
        pageSize = pageSize or 10
        stmt = stmt.offset((page - 1) * pageSize).limit(pageSize)
        total_pages = math.ceil(total_items / pageSize)
    elif total_items > 0:
        total_pages = 1
    else:
        total_pages = 0

    invites = (await db.execute(stmt)).scalars().all()

    # Traigo los clubs del rival
    rival_ids = set()  # Para consulta sin repetidos
    for invite in invites:
        if invite.sender_id == user.id:
            rival_ids.add(invite.opponent_id)
        else:
            rival_ids.add(invite.sender_id)
    stmt_clubs = select(Club).where(Club.owner_id.in_(rival_ids))
    clubs = (await db.execute(stmt_clubs)).scalars().all()
    clubs_by_owner = {}  # Diccionario para encontrar mas rapido
    for club in clubs:
        clubs_by_owner[club.owner_id] = club

    # Traigo los partidos para saber el resultado
    match_ids = set()
    for invite in invites:
        if invite.match_id is not None:
            match_ids.add(invite.match_id)
    matches = (await db.execute(select(Match).where(Match.id.in_(match_ids)))).scalars().all()
    matches_by_id = {}
    for friendly_match in matches:
        matches_by_id[friendly_match.id] = friendly_match

    # Armo respuesta
    items = []
    for invite in invites:
        user_is_sender = invite.sender_id == user.id

        if user_is_sender:
            rival_user_id = invite.opponent_id
        else:
            rival_user_id = invite.sender_id

        rival_club = clubs_by_owner.get(rival_user_id)
        if rival_club is None:
            raise NotFoundError(message="El club del oponente no existe")

        if invite.match_id is not None:
            match = matches_by_id.get(invite.match_id)
        else:
            match = None

        result = None
        if invite.status == FriendlyStatus.FINISHED and match is not None:
            if match.home_club_id == rival_club.id:
                result = FriendlyResult(
                    user_score=match.away_score,
                    opponent_score=match.home_score,
                )
            else:
                result = FriendlyResult(
                    user_score=match.home_score,
                    opponent_score=match.away_score,
                )

        items.append(
            FriendlyListItem(
                id=invite.id,
                opponent_club=FriendlyOpponentClub(
                    id=rival_club.id,
                    name=rival_club.name,
                    avatar_url=rival_club.avatar_url,
                ),
                status=invite.status,
                user_is_sender=user_is_sender,
                result=result,
            )
        )

    response = FriendlyListResponse(
        items=items,
        total_pages=total_pages,
    )

    return response
