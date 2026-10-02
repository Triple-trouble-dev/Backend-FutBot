import math
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import BadRequestError
from futbot_server.models import FriendlyInvite, FriendlyStatus, FriendRequest, RequestStatus, User
from futbot_server.schemas.inbox import InboxItem, InboxItemType, PaginatedInboxResponse, SimpleUser


# HELPERS
def _created_at(item: InboxItem) -> datetime:
    return item.created_at


# Listar amistosos y solicitudes de amistad disponibles
# BD: FriendlyInvite (invitacion a amistoso) y FriendRequest(invitacion de amistad)
async def list_inbox_service(
    db: AsyncSession,
    user: User,
    status: RequestStatus | None = None,
    page: int | None = None,
    pageSize: int | None = 10,
) -> PaginatedInboxResponse:
    # Paginas validas
    if page is not None and page < 1:
        raise BadRequestError(message="page debe ser mayor o igual a 1")
    if pageSize is not None and pageSize < 1:
        raise BadRequestError(message="pageSize debe ser mayor o igual a 1")

    # ME TRAIGO LOS PARTIDOS AMISTOSOS PRIMERO

    # Lista filter para traerme las invitaciones que me pertenecen
    filters = [or_(FriendlyInvite.sender_id == user.id, FriendlyInvite.opponent_id == user.id)]

    # Elimino los terminados
    filters.append(FriendlyInvite.status != FriendlyStatus.FINISHED)

    # Si status no es None, clasificar por status
    if status is not None:
        filters.append(FriendlyInvite.status == status)

    # Consulta a la base de datos
    stmt1 = (
        select(FriendlyInvite)
        .where(*filters)
        .order_by(FriendlyInvite.created_at.desc(), FriendlyInvite.id.desc())
    )
    matchs = (await db.execute(stmt1)).scalars().all()

    # ME TRAIGO LAS SOLICITUDES DE AMISTAD AHORA

    # Lista filter para traerme las solicitudes que me pertenecen
    filters = [or_(FriendRequest.sender_id == user.id, FriendRequest.receiver_id == user.id)]

    # Si status no es None, clasificar por status
    if status is not None:
        filters.append(FriendRequest.status == status)

    # COnsulta a la base de datos
    stmt2 = (
        select(FriendRequest)
        .where(*filters)
        .order_by(FriendRequest.created_at.desc(), FriendRequest.id.desc())
    )
    friendships = (await db.execute(stmt2)).scalars().all()

    # Tengo que traer los usuarios para obtener los nombres
    user_ids = set()
    for invite in matchs:
        user_ids.add(invite.sender_id)
        user_ids.add(invite.opponent_id)
    for request in friendships:
        user_ids.add(request.sender_id)
        user_ids.add(request.receiver_id)

    users = (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()

    users_by_id = {}
    for a_user in users:
        users_by_id[a_user.id] = SimpleUser(id=a_user.id, username=a_user.username)

    # Junto todo en una sola lista
    items = []
    for invite in matchs:
        items.append(
            InboxItem(
                id=invite.id,
                type=InboxItemType.FRIENDLY_INVITE,
                sender=users_by_id[invite.sender_id],
                recipient=users_by_id[invite.opponent_id],
                status=invite.status,
                created_at=invite.created_at,
            )
        )

    for request in friendships:
        items.append(
            InboxItem(
                id=request.id,
                type=InboxItemType.FRIEND_REQUEST,
                sender=users_by_id[request.sender_id],
                recipient=users_by_id[request.receiver_id],
                status=request.status,
                created_at=request.created_at,
            )
        )

    # Ordeno por fecha de creacion
    items.sort(key=_created_at, reverse=True)

    # Paginacion
    total_items = len(items)

    if page is not None:
        pageSize = pageSize or 10
        start = (page - 1) * pageSize
        items = items[start : start + pageSize]
        total_pages = math.ceil(total_items / pageSize)
    else:
        total_pages = 1 if items else 0

    response = PaginatedInboxResponse(items=items, total_pages=total_pages)

    return response
