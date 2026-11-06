from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from futbot_server.core.dependecies import calculate_pagination
from futbot_server.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from futbot_server.core.websockets import ws_manager
from futbot_server.models import FriendRequest, Friendship, User
from futbot_server.models.enums import RequestStatus
from futbot_server.schemas.friends import (
    FriendRequestResponse,
    FriendSearchItem,
    FriendSearchResponse,
)
from futbot_server.schemas.inbox import InboxItemType


async def search_friends(
    db: AsyncSession, current_user_id: str, q: str | None, page: int | None, page_size: int | None
) -> FriendSearchResponse:
    is_participant = or_(
        Friendship.user_id == current_user_id,
        Friendship.friend_id == current_user_id,
    )

    load_user_with_club = joinedload(Friendship.user).joinedload(User.club)
    load_friend_with_club = joinedload(Friendship.friend).joinedload(User.club)

    stmt = (
        select(Friendship).options(load_user_with_club, load_friend_with_club).where(is_participant)
    )

    result = await db.execute(stmt)
    friendships = result.scalars().all()

    friends = []
    for fs in friendships:
        if fs.user_id == current_user_id:
            friends.append(fs.friend)
        else:
            friends.append(fs.user)

    if q:
        filtered_friends = []
        for f in friends:
            if q.lower() in f.username.lower():
                filtered_friends.append(f)
        friends = filtered_friends

    calc = calculate_pagination(page, page_size, len(friends))
    paginated = friends[calc.offset : calc.offset + calc.page_size]

    return FriendSearchResponse(
        items=[FriendSearchItem.model_validate(friend) for friend in paginated],
        total_pages=calc.total_pages,
    )


async def respond_friend_request(
    db: AsyncSession,
    current_user_id: str,
    request_id: str,
    status: RequestStatus,
) -> FriendRequestResponse:
    friend_request = await db.get(FriendRequest, request_id)
    if not friend_request:
        raise NotFoundError("Solicitud de amistad no encontrada")

    if status == RequestStatus.PENDING:
        raise ValidationError(
            "No podes elejir un estatus PENDING, tiene que ser ACCEPTED o REJECTED"
        )

    if friend_request.receiver_id != current_user_id:
        raise ForbiddenError(message="No tienes permiso para responder esta solicitud")

    if friend_request.status != RequestStatus.PENDING:
        raise BadRequestError("La solicitud ya fue respondida previamente")

    # search if there is already friendship between the two users
    friendship_query = await db.execute(
        select(Friendship).where(
            or_(
                and_(
                    Friendship.user_id == friend_request.sender_id,
                    Friendship.friend_id == friend_request.receiver_id,
                ),
                and_(
                    Friendship.user_id == friend_request.receiver_id,
                    Friendship.friend_id == friend_request.sender_id,
                ),
            ),
        )
    )
    if friendship_query.scalar_one_or_none() is not None:
        raise BadRequestError(message="Ya son amigos")

    # since it is either accepted or rejected we change status here
    friend_request.status = status

    if status == RequestStatus.ACCEPTED:
        friendship = Friendship(
            user_id=friend_request.sender_id,
            friend_id=friend_request.receiver_id,
        )
        db.add(friendship)

    await db.commit()
    await db.refresh(friend_request)

    await ws_manager.send_personal_message(
        friend_request.sender_id,
        {
            "event": "INBOX_UPDATE",
            "data": {
                "id": str(friend_request.id),
                "type": InboxItemType.FRIEND_REQUEST.value,
                "status": friend_request.status.value,
            },
        },
    )

    return FriendRequestResponse(
        sender_id=friend_request.sender_id,
        receiver_id=friend_request.receiver_id,
        status=friend_request.status,
    )


# auxiliares --------------------------
async def exists_friendship_db(db: AsyncSession, user_id_1: str, user_id_2: str) -> bool:
    friendship = await db.execute(
        select(Friendship).where(
            or_(
                and_(Friendship.user_id == user_id_1, Friendship.friend_id == user_id_2),
                and_(Friendship.user_id == user_id_2, Friendship.friend_id == user_id_1),
            ),
        )
    )

    result = friendship.scalar_one_or_none()
    if result is not None:
        return True

    return False


async def exists_request_db(db: AsyncSession, user_id_1: str, user_id_2: str) -> bool:
    request = await db.execute(
        select(FriendRequest).where(
            or_(
                and_(FriendRequest.receiver_id == user_id_1, FriendRequest.sender_id == user_id_2),
                and_(FriendRequest.receiver_id == user_id_2, FriendRequest.sender_id == user_id_1),
            ),
            FriendRequest.status == RequestStatus.PENDING,
        )
    )

    result = request.scalar_one_or_none()
    if result is not None:
        return True

    return False


# --------------------------------------------
# Enviar solicitud de amistad ----------------
# --------------------------------------------
async def generate_friend_request(
    db: AsyncSession, user_receiver_id: str, current_user_id: str
) -> FriendRequest:
    if user_receiver_id == current_user_id:
        raise BadRequestError("Usuario receptor inválido") from None

    user_reciver = await db.get(User, user_receiver_id)
    exist_friendship = await exists_friendship_db(db, user_receiver_id, current_user_id)
    exist_request = await exists_request_db(db, user_receiver_id, current_user_id)

    if user_reciver is None:
        raise NotFoundError("Usuario no encontrado") from None

    if exist_friendship:
        raise ConflictError("Los usuarios ya son amigos") from None

    if exist_request:
        raise ConflictError("Ya existe una solicitud pendiente") from None

    new_friend_request = FriendRequest(
        sender_id=current_user_id, receiver_id=user_receiver_id, status=RequestStatus.PENDING
    )
    db.add(new_friend_request)
    await db.commit()
    await db.refresh(new_friend_request)

    await ws_manager.send_personal_message(
        new_friend_request.receiver_id,
        {
            "event": "INBOX_NEW",
            "data": {
                "id": str(new_friend_request.id),
                "type": InboxItemType.FRIEND_REQUEST.value,
                "status": new_friend_request.status.value,
            },
        },
    )

    return new_friend_request
