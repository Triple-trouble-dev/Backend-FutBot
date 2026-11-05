from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.dependecies import calculate_pagination
from futbot_server.core.exceptions import BadRequestError
from futbot_server.models import ClubStatistics
from futbot_server.models.club import Club
from futbot_server.models.user import User
from futbot_server.schemas.ranking import ItemRankingResponse, RankingPaginatedResponse


async def get_global_ranking_endpoint(
    db: AsyncSession, q: str | None, page: int | None, page_size: int | None, user: User
) -> RankingPaginatedResponse:

    if page is not None and page < 1:
        raise BadRequestError("page debe ser mayor o igual a 1")
    if page_size is not None and page_size < 1:
        raise BadRequestError("pageSize debe ser mayor o igual a 1")

    # row_number le pone un numero a cada fila
    # sintaxis: func.row_number().over(order_by="como ordenarlo")
    position = (
        func.row_number()
        .over(
            # Sistema de desempate:
            order_by=(
                ClubStatistics.points.desc(),
                ClubStatistics.goals_for.desc(),
                ClubStatistics.goals_against.asc(),
                ClubStatistics.club_id.asc(),
            )  # agregar mas sistema de desempate
        )
        .label("position")
    )

    # me hago subquery de todo junto porque traerlo de a uno y armarlo es un lio
    ranked = (
        select(
            position,
            Club.id.label("club_id"),  # Para poder accederlo al armar los items
            Club.name,
            Club.avatar_url,
            ClubStatistics.points,
            ClubStatistics.wins,
            ClubStatistics.losses,
            ClubStatistics.goals_for,
            ClubStatistics.goals_against,
        )
        .join(ClubStatistics, ClubStatistics.club_id == Club.id)
        .where(ClubStatistics.matches_played > 0)
        .subquery()  # Una tabla temporal sobre la que despues puedo hacer consultas
        # accedo con ranked.c.columna
    )

    # aplico q
    filters = []
    if q and q.strip():
        filters.append(ranked.c.name.icontains(q.strip(), autoescape=True))

    # Paginacion
    total = (await db.scalar(select(func.count()).select_from(ranked).where(*filters))) or 0
    calc = calculate_pagination(page, page_size, total)

    # traigo la pagina ordenada por position
    rows = (
        await db.execute(
            select(ranked)
            .where(*filters)
            .order_by(ranked.c.position)
            .offset(calc.offset)
            .limit(calc.page_size)
        )
    ).all()

    # armar los items
    user_club_id = user.club.id if user.club else None
    items = [
        ItemRankingResponse(
            position=row.position,
            club_id=row.club_id,
            name=row.name,
            avatar_url=row.avatar_url,
            points=row.points,
            wins=row.wins,
            losses=row.losses,
            goals_for=row.goals_for,
            goals_against=row.goals_against,
            is_user_club=(row.club_id == user_club_id),
        )
        for row in rows
    ]
    return RankingPaginatedResponse(items=items, total_pages=calc.total_pages)
