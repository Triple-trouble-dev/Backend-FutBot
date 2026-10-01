import math

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from futbot_server.models import Friendship, User
from futbot_server.schemas.friends import FriendSearchItem, FriendSearchResponse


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
