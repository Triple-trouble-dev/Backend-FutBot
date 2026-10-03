import math

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import ForbiddenError, NotFoundError
from futbot_server.models import Club
from futbot_server.models.behavior import Behavior
from futbot_server.models.user import User
from futbot_server.schemas.behaviors import (
    BehaviorCreate,
    BehaviorResponseItem,
    PaginatedBehaviorResponse,
    PaginationMeta,
)


async def get_club_for_owner(db: AsyncSession, club_id: str, current_user: User) -> Club:
    club = await db.get(Club, club_id)
    if club is None:
        raise NotFoundError("Club no encontrado")

    if current_user.id != club.owner_id:
        raise ForbiddenError("No es el dueño del club")

    return club


async def get_club_from_user(db: AsyncSession, current_user: User) -> Club:
    if current_user.club is None:
        raise NotFoundError("Club no encontrado")
    return current_user.club


async def create_behavior(db: AsyncSession, data: BehaviorCreate, current_user: User) -> Behavior:
    get_club = await get_club_from_user(db, current_user)

    new_Behavior = Behavior(
        club_id=get_club.id,
        name=data.name,
        code=data.code,
        club=get_club,
    )

    db.add(new_Behavior)
    await db.commit()
    await db.refresh(new_Behavior)

    return new_Behavior


async def list_behaviors_service(
    db: AsyncSession,
    user: User,
    page: int = 1,
    page_size: int = 10,
    q: str | None = None,
) -> PaginatedBehaviorResponse:
    club = await get_club_from_user(db, user)

    # make sure it isnt negative
    safe_page = max(1, page)
    safe_page_size = max(1, page_size)

    count_query = select(func.count(Behavior.id)).where(Behavior.club_id == club.id)
    items_query = select(Behavior).where(Behavior.club_id == club.id)

    # filter by name if search term (q) is provided
    if q and q.strip():
        search_filter = f"%{q.strip()}%"
        count_query = count_query.where(Behavior.name.ilike(search_filter))
        items_query = items_query.where(Behavior.name.ilike(search_filter))

    count_result = await db.execute(count_query)
    total_items = count_result.scalar_one()

    # calculate total pages
    total_pages = math.ceil(total_items / safe_page_size) if total_items > 0 else 0
    offset = (safe_page - 1) * safe_page_size

    # apply ordering and pagination
    items_query = (
        items_query.order_by(Behavior.name.asc(), Behavior.id.asc())
        .offset(offset)
        .limit(safe_page_size)
    )

    items_result = await db.execute(items_query)
    behaviors = items_result.scalars().all()

    items = [
        BehaviorResponseItem(
            id=str(b.id),
            name=b.name,
        )
        for b in behaviors
    ]

    meta = PaginationMeta(
        totalItems=total_items,
        itemCount=len(items),
        itemsPerPage=safe_page_size,
        totalPages=total_pages,
        currentPage=safe_page,
    )

    return PaginatedBehaviorResponse(data=items, meta=meta)
