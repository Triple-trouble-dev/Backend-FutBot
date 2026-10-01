import math

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from futbot_server.core.exceptions import (
    BadRequestError,
    NotFoundError,
)
from futbot_server.models import FriendRequest, Friendship, User
from futbot_server.models.enums import RequestStatus
from futbot_server.schemas.friends import (
    FriendRequestResponse,
    FriendSearchItem,
    FriendSearchResponse,
)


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

    if page_size is None:
        page_size = 10

    # sin paginación -> se devuelve todo
    if page is None:
        paginated = friends
        tot_pages = 1 if friends else 0
    else:
        total = len(friends)
        start = (page - 1) * page_size
        paginated = friends[start : start + page_size]
        tot_pages = math.ceil(total / page_size)

    return FriendSearchResponse(
        items=[FriendSearchItem.model_validate(friend) for friend in paginated],
        total_pages=tot_pages,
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
        raise BadRequestError(
            "No podes elejir un estatus PENDING, tiene que ser ACCEPTED o REJECTED"
        )

    if friend_request.receiver_id != current_user_id:
        raise BadRequestError(message="No tienes permiso para responder esta solicitud")

    if friend_request.status != RequestStatus.PENDING:
        raise BadRequestError("La solicitud ya fue respondida previamente")

    # search if theres already firendship between the two users
    firendship_query = await db.execute(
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
    if firendship_query.scalar_one_or_none() is not None:
        raise BadRequestError(message="Ya son amigos")

    # since its either ACCEPTED or REJECTED we change it here
    friend_request.status = status

    if status == RequestStatus.ACCEPTED:
        friendship = Friendship(
            user_id=friend_request.sender_id,
            # or current_user_id, in the precondition of this function both are the same
            friend_id=friend_request.receiver_id,
        )

        db.add(friendship)

    await db.commit()
    await db.refresh(friend_request)

    return FriendRequestResponse(
        sender_id=friend_request.sender_id,
        receiver_id=friend_request.receiver_id,
        status=friend_request.status,
    )
