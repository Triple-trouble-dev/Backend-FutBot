import math

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from futbot_server.models.club import Club, Lineup, LineupPlayer
from futbot_server.models.competition import Match
from futbot_server.models.enums import FriendlyStatus, LineupRole, MatchType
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
    LineupInput,
    ResolveFriendlyRequest,
    ResolveFriendlyResponse,
)
from futbot_server.schemas.match import MatchCreatePayload
from futbot_server.services.lineup import get_starting_position
from futbot_server.services.match import create_match_service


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
                match_id=invite.match_id,
                result=result,
            )
        )

    response = FriendlyListResponse(
        items=items,
        total_pages=total_pages,
    )

    return response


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

        sender_club = await get_club(db, invite.sender_id)

        home_lineup = await db.get(
            Lineup,
            invite.sender_lineup_id,
            options=[
                selectinload(Lineup.lineup_players)
                .selectinload(LineupPlayer.player)
                .selectinload(Player.behavior)
            ],
        )

        if not home_lineup:
            raise NotFoundError("La alineación del oponente ya no existe")

        # Persistir el lineup del visitante (away) en la base de datos
        away_lineup = Lineup(positions=data.lineup.formation)
        db.add(away_lineup)
        await db.flush()

        for starter in data.lineup.starters:
            db.add(
                LineupPlayer(
                    lineup_id=away_lineup.id,
                    player_id=starter.id,
                    role=LineupRole.STARTER,
                    order=starter.order,
                )
            )

        for order, sub_id in enumerate(data.lineup.substitutes, start=1):
            db.add(
                LineupPlayer(
                    lineup_id=away_lineup.id,
                    player_id=sub_id,
                    role=LineupRole.SUBSTITUTE,
                    order=order,
                )
            )

        await db.flush()

        # 4. Consultar los stats y comportamientos de los titulares AWAY
        away_starter_ids = [s.id for s in data.lineup.starters]
        away_players_result = await db.execute(
            select(Player)
            .options(selectinload(Player.behavior))
            .where(Player.id.in_(away_starter_ids))
        )
        away_players = away_players_result.scalars().all()

        # Mapeamos rápido los orders que vinieron en el request
        away_order_map = {s.id: s.order for s in data.lineup.starters}

        # 5. POBLAR PLAYERS Y SCRIPTS
        players_dict = {}
        scripts_dict = {}

        # -- Poblar Home --
        for lp in home_lineup.lineup_players:
            if lp.role == LineupRole.STARTER:
                player_id = str(lp.player.id)
                players_dict[player_id] = {
                    "team": "home",
                    "position": get_starting_position("home", lp.order),
                    "cooldown": 0,
                    "pacss": {
                        "speed": lp.player.speed,
                        "control": lp.player.control,
                        "power": lp.player.power,
                        "agility": lp.player.agility,
                        "strength": lp.player.strength,
                    },
                }
                scripts_dict[player_id] = lp.player.behavior.code if lp.player.behavior else ""

        # -- Poblar Away --
        for p in away_players:
            player_id = str(p.id)
            order = away_order_map[player_id]
            players_dict[player_id] = {
                "team": "away",
                "position": get_starting_position("away", order),
                "cooldown": 0,
                "pacss": {
                    "speed": p.speed,
                    "control": p.control,
                    "power": p.power,
                    "agility": p.agility,
                    "strength": p.strength,
                },
            }
            scripts_dict[player_id] = p.behavior.code if p.behavior else ""

        payload = MatchCreatePayload(
            players=players_dict,
            scripts=scripts_dict,
            duration=300,
            type=MatchType.FRIENDLY,
            league_id=None,
            round=None,
            home_club_id=str(sender_club.id),
            away_club_id=str(club.id),
            home_lineup_id=str(invite.sender_lineup_id),
            away_lineup_id=str(away_lineup.id),
        )

        match_id = await create_match_service(db, payload)

        invite.status = FriendlyStatus.ACCEPTED
        invite.match_id = match_id
    else:
        invite.status = FriendlyStatus.REJECTED

    await db.commit()
    await db.refresh(invite)
    friendly_response = ResolveFriendlyResponse(
        id=invite.id,
        status=invite.status,
        sender_id=invite.sender_id,
        opponent_id=invite.opponent_id,
        match_id=invite.match_id,
    )

    return friendly_response
