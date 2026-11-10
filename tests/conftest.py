import uuid
from collections.abc import AsyncGenerator, Generator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from futbot_server.core.config import settings
from futbot_server.core.database import get_db_session
from futbot_server.core.security import create_access_token
from futbot_server.main import app
from futbot_server.models import User
from futbot_server.models.club import Club, Lineup, LineupPlayer
from futbot_server.models.player import Player

# engine de testing con NullPool para evitar problemas de loop con asyncpg
test_engine = create_async_engine(settings.database_url, poolclass=NullPool, echo=False)
TestingSessionLocal = async_sessionmaker(
    bind=test_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
)


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    async with TestingSessionLocal() as session:
        yield session


# override de la sesion de bd para fastapi
@pytest.fixture(autouse=True)
def override_db_dependency(db_session: AsyncSession) -> Generator[None, None, None]:
    async def _get_test_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db_session] = _get_test_db
    yield
    app.dependency_overrides.pop(get_db_session, None)


# helpers para crear usuarios y clubes
async def _create_user(db: AsyncSession, prefix: str) -> User:
    user = User(
        username=f"{prefix}_{uuid.uuid4().hex[:8]}",
        email=f"{prefix}_{uuid.uuid4().hex[:8]}@example.com",
        password_hash="hash",
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def _cleanup_club(db: AsyncSession, club_id: str) -> None:
    res = await db.execute(select(Club.lineup_id).where(Club.id == club_id))
    lineup_id = res.scalar_one_or_none()
    if lineup_id:
        await db.execute(delete(LineupPlayer).where(LineupPlayer.lineup_id == lineup_id))
        await db.execute(delete(Lineup).where(Lineup.id == lineup_id))
    await db.execute(delete(Player).where(Player.club_id == club_id))
    await db.execute(delete(Club).where(Club.id == club_id))
    await db.commit()


@pytest_asyncio.fixture
async def test_user(db_session: AsyncSession) -> AsyncGenerator[User, None]:
    user = await _create_user(db_session, "user")
    yield user
    await db_session.execute(delete(User).where(User.id == user.id))
    await db_session.commit()


@pytest_asyncio.fixture
async def other_user(db_session: AsyncSession) -> AsyncGenerator[User, None]:
    user = await _create_user(db_session, "other")
    yield user
    await db_session.execute(delete(User).where(User.id == user.id))
    await db_session.commit()


# headers con tokens jwt
@pytest.fixture
def auth_headers(test_user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(test_user.id)}"}


@pytest.fixture
def other_auth_headers(other_user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(other_user.id)}"}


@pytest_asyncio.fixture
async def test_club(db_session: AsyncSession, test_user: User) -> AsyncGenerator[Club, None]:
    club = Club(
        owner_id=test_user.id,
        name=f"Club_{uuid.uuid4().hex[:8]}",
        avatar_url="https://example.com/avatar.png",
        primary_color="#FF0000",
        secondary_color="#FFFFFF",
    )
    db_session.add(club)
    await db_session.commit()
    await db_session.refresh(club)

    yield club
    await _cleanup_club(db_session, club.id)


@pytest_asyncio.fixture
async def other_club(db_session: AsyncSession, other_user: User) -> AsyncGenerator[Club, None]:
    club = Club(
        owner_id=other_user.id,
        name=f"Other_{uuid.uuid4().hex[:8]}",
        avatar_url="https://example.com/other.png",
        primary_color="#00FF00",
        secondary_color="#000000",
    )
    db_session.add(club)
    await db_session.commit()
    await db_session.refresh(club)

    yield club
    await _cleanup_club(db_session, club.id)


# crea 7 jugadores: los primeros 6 activos y el 7 inactivo
@pytest_asyncio.fixture
async def test_players(
    db_session: AsyncSession, test_club: Club
) -> AsyncGenerator[list[Player], None]:
    players = [
        Player(
            club_id=test_club.id,
            name=f"P_{i}",
            number=i,
            power=60,
            agility=60,
            control=60,
            speed=60,
            strength=60,
            is_active=(i != 7),
        )
        for i in range(1, 8)
    ]
    for p in players:
        db_session.add(p)
    await db_session.commit()
    for p in players:
        await db_session.refresh(p)

    yield players
    ids = [p.id for p in players]
    await db_session.execute(delete(LineupPlayer).where(LineupPlayer.player_id.in_(ids)))
    await db_session.execute(delete(Player).where(Player.club_id == test_club.id))
    await db_session.commit()


@pytest_asyncio.fixture
async def other_club_player(
    db_session: AsyncSession, other_club: Club
) -> AsyncGenerator[Player, None]:
    player = Player(
        club_id=other_club.id,
        name="Alien",
        number=1,
        power=60,
        agility=60,
        control=60,
        speed=60,
        strength=60,
        is_active=True,
    )
    db_session.add(player)
    await db_session.commit()
    await db_session.refresh(player)

    yield player
    await db_session.execute(delete(LineupPlayer).where(LineupPlayer.player_id == player.id))
    await db_session.execute(delete(Player).where(Player.id == player.id))
    await db_session.commit()


# cliente httpx para pegarle a los endpoints
@pytest_asyncio.fixture
async def async_client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
