from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.dependecies import calculate_pagination
from futbot_server.models import User
from futbot_server.models.enums import OnboardingState
from futbot_server.schemas.users import UserSearchItem, UserSearchResponse


async def search_users(
    db: AsyncSession, current_user_id: str, q: str, page: int | None, page_size: int | None
) -> UserSearchResponse:
    filter_users = (
        User.id != current_user_id,
        User.username.icontains(q, autoescape=True),
    )
    query = select(User).where(*filter_users).order_by(User.username, User.id)

    number_users = await db.scalar(select(func.count()).select_from(User).where(*filter_users))
    if number_users is None:
        number_users = 0

    calc = calculate_pagination(page, page_size, number_users)

    result = await db.scalars(query.offset(calc.offset).limit(calc.page_size))
    users = result.all()

    return UserSearchResponse(
        items=[UserSearchItem.model_validate(user) for user in users],
        total_pages=calc.total_pages,
    )


async def update_onboarding(db: AsyncSession, user_id: str, status: OnboardingState) -> User | None:
    user = await db.get(User, user_id)

    if user:
        user.onboarding_status = status
        await db.commit()
        await db.refresh(user)

    return user
