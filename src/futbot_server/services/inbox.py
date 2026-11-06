from datetime import datetime

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.dependecies import calculate_pagination
from futbot_server.core.exceptions import BadRequestError, NotFoundError
from futbot_server.core.websockets import ws_manager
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
    filters = [or_(FriendlyInvite.sender_id == user.id, FriendlyInvite.opponent_id == user.id)]

    if status is not None:
        filters.append(FriendlyInvite.status == status)

    stmt1 = (
        select(FriendlyInvite)
        .where(*filters)
        .order_by(FriendlyInvite.created_at.desc(), FriendlyInvite.id.desc())
    )
    matchs = (await db.execute(stmt1)).scalars().all()

    # ME TRAIGO LAS SOLICITUDES DE AMISTAD AHORA
    filters = [or_(FriendRequest.sender_id == user.id, FriendRequest.receiver_id == user.id)]

    if status is not None:
        filters.append(FriendRequest.status == status)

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
                match_id=invite.match_id,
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
    calc = calculate_pagination(page, pageSize, len(items))
    items = items[calc.offset : calc.offset + calc.page_size]

    response = PaginatedInboxResponse(items=items, total_pages=calc.total_pages)

    return response


async def mark_match_as_finished_service(db: AsyncSession, match_id: str) -> None:
    stmt_select = select(FriendlyInvite).where(FriendlyInvite.match_id == match_id)
    invite = (await db.execute(stmt_select)).scalar_one_or_none()

    if not invite:
        raise NotFoundError(message="Invitación al amistoso no encontrada")

    stmt = (
        update(FriendlyInvite)
        .where(FriendlyInvite.match_id == match_id)
        .values(status=FriendlyStatus.FINISHED)
    )
    await db.execute(stmt)
    await db.commit()

    payload = {
        "event": "INBOX_UPDATE",
        "data": {
            "id": invite.id,
            "type": InboxItemType.FRIENDLY_INVITE.value,
            "match_id": match_id,
            "status": FriendlyStatus.FINISHED.value,
        },
    }

    await ws_manager.send_personal_message(invite.sender_id, payload)
    await ws_manager.send_personal_message(invite.opponent_id, payload)
