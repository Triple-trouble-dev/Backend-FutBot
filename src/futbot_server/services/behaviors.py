import math

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.models.behavior import Behavior
from futbot_server.models.user import User
from futbot_server.schemas.behaviors import (
    BehaviorResponseItem,
    PaginatedBehaviorResponse,
    PaginationMeta,
)


async def list_behaviors_service(
    db: AsyncSession,
    page: int = 1,
    page_size: int = 10,
    q: str | None = None,
    user: User | None = None,
) -> PaginatedBehaviorResponse:
    # make sure it isnt negative
    safe_page = max(1, page)
    safe_page_size = max(1, page_size)

    count_query = select(func.count(Behavior.id))
    items_query = select(Behavior)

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
            type=getattr(b, "type", None),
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
