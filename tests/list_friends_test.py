from unittest.mock import AsyncMock, MagicMock

import pytest

from futbot_server.services.friends import search_friends


def make_friend(user_id: str, username: str) -> MagicMock:
    club = MagicMock(id=f"club-{user_id}", avatar_url="http://img/avatar.png")
    club.name = f"Club {username}"
    return MagicMock(id=user_id, username=username, club=club)


def make_friendship(
    current_user_id: str, other_user: MagicMock, current_is_sender: bool
) -> MagicMock:
    # Simula una fila de Friendship
    fs = MagicMock()
    if current_is_sender:
        fs.user_id = current_user_id
        fs.friend_id = other_user.id
        fs.friend = other_user
        fs.user = MagicMock(id=current_user_id)
    else:
        fs.user_id = other_user.id
        fs.friend_id = current_user_id
        fs.user = other_user
        fs.friend = MagicMock(id=current_user_id)
    return fs


def make_db(friendships):
    scalars_result = MagicMock()
    scalars_result.all.return_value = friendships

    result = MagicMock()
    result.scalars.return_value = scalars_result

    mock_db = AsyncMock()
    mock_db.execute.return_value = result
    return mock_db


# ---------------------------------------------------------------------------------
# search_friends (service)
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_friends_without_page_returns_all():
    # sin page
    juan = make_friend("u-1", "juan")
    juana = make_friend("u-2", "juana")
    friendships = [
        make_friendship("u-0", juan, current_is_sender=True),
        make_friendship("u-0", juana, current_is_sender=False),
    ]
    mock_db = make_db(friendships)

    response = await search_friends(mock_db, current_user_id="u-0", q=None, page=None, page_size=10)

    assert [item.username for item in response.items] == ["juan", "juana"]
    assert response.total_pages == 1


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_friends_resolves_the_other_user_regardless_of_side():
    # el usuario logueado puede estar en user_id o en friend_id de cada fila
    juan = make_friend("u-1", "juan")
    friendships = [make_friendship("u-0", juan, current_is_sender=True)]
    mock_db = make_db(friendships)

    response = await search_friends(mock_db, current_user_id="u-0", q=None, page=None, page_size=10)

    assert len(response.items) == 1
    assert response.items[0].id == "u-1"
    assert response.items[0].username == "juan"


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_friends_filters_by_q():
    juan = make_friend("u-1", "juan")
    pedro = make_friend("u-2", "pedro")
    friendships = [
        make_friendship("u-0", juan, current_is_sender=True),
        make_friendship("u-0", pedro, current_is_sender=True),
    ]
    mock_db = make_db(friendships)

    response = await search_friends(
        mock_db, current_user_id="u-0", q="jua", page=None, page_size=10
    )

    assert [item.username for item in response.items] == ["juan"]


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_friends_no_matches_returns_empty_list():
    # ningún amigo coincide con la búsqueda
    juan = make_friend("u-1", "juan")
    friendships = [make_friendship("u-0", juan, current_is_sender=True)]
    mock_db = make_db(friendships)

    response = await search_friends(
        mock_db, current_user_id="u-0", q="zzz", page=None, page_size=10
    )

    assert response.items == []
    assert response.total_pages == 0


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_friends_with_page_calculates_total_pages():
    # 25 amigos con pageSize=10 -> 3 páginas, solo 10 en la página 1
    friends = [make_friend(f"u-{i}", f"juan{i}") for i in range(25)]
    friendships = [make_friendship("u-0", f, current_is_sender=True) for f in friends]
    mock_db = make_db(friendships)

    response = await search_friends(mock_db, current_user_id="u-0", q=None, page=1, page_size=10)

    assert len(response.items) == 10
    assert response.total_pages == 3


# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_friends_with_page_and_no_matches():
    # con page y sin coincidencias
    mock_db = make_db([])

    response = await search_friends(mock_db, current_user_id="u-0", q="zzz", page=1, page_size=10)

    assert response.items == []
    assert response.total_pages == 0
