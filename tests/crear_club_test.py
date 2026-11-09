import io
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import UploadFile
from pydantic import ValidationError

from futbot_server.api.routes.clubs import create_club
from futbot_server.core.exceptions import ConflictError
from futbot_server.core.exceptions import ValidationError as ClubValidationError
from futbot_server.schemas.club import ClubCreate
from futbot_server.services.club import create_club_service


def make_club_data() -> ClubCreate:
    return ClubCreate(
        name="Racing",
        primary_color="#FF0000",
        secondary_color="#0000FF",
    )


def make_upload_file(content: bytes, content_type: str, filename: str = "avatar.png") -> UploadFile:
    return UploadFile(
        filename=filename, file=io.BytesIO(content), headers={"content-type": content_type}
    )


# ---------------------------------------------------------------------------------
# ClubCreate (schema)
# ---------------------------------------------------------------------------------
def test_club_create_valid_payload():
    club = make_club_data()

    assert club.name == "Racing"
    assert club.primary_color == "#FF0000"
    assert club.secondary_color == "#0000FF"


def test_club_create_rejects_short_name():
    with pytest.raises(ValidationError):
        ClubCreate(name="a", primary_color="#FF0000", secondary_color="#0000FF")


def test_club_create_rejects_invalid_color():
    with pytest.raises(ValidationError):
        ClubCreate(name="Racing", primary_color="rojo", secondary_color="#0000FF")


# ---------------------------------------------------------------------------------
# create_club_service (service)
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_club_success():
    user = MagicMock(id="user-1")
    club_data = make_club_data()

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result
    mock_db.add = MagicMock()

    with patch(
        "futbot_server.services.club.upload_avatar",
        new=AsyncMock(return_value="http://minio/futbot-uploads/avatars/abc.png"),
    ):
        club = await create_club_service(
            db=mock_db,
            user=user,
            club_data=club_data,
            avatar_file=io.BytesIO(b"fake-image-bytes"),
            avatar_content_type="image/png",
            avatar_filename="logo.png",
        )

    assert club.name == "Racing"
    assert club.avatar_url == "http://minio/futbot-uploads/avatars/abc.png"
    assert club.owner_id == "user-1"
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_create_club_user_already_has_club():
    user = MagicMock(id="user-1")
    club_data = make_club_data()

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    with pytest.raises(ConflictError):
        await create_club_service(
            db=mock_db,
            user=user,
            club_data=club_data,
            avatar_file=io.BytesIO(b"fake-image-bytes"),
            avatar_content_type="image/png",
            avatar_filename="logo.png",
        )

    mock_db.add.assert_not_called()


@pytest.mark.asyncio
async def test_create_club_name_already_in_use():
    user = MagicMock(id="user-1")
    club_data = make_club_data()

    no_club_result = MagicMock()
    no_club_result.scalar_one_or_none.return_value = None

    name_taken_result = MagicMock()
    name_taken_result.scalar_one_or_none.return_value = MagicMock()

    mock_db = AsyncMock()
    mock_db.execute.side_effect = [no_club_result, name_taken_result]

    with pytest.raises(ConflictError):
        await create_club_service(
            db=mock_db,
            user=user,
            club_data=club_data,
            avatar_file=io.BytesIO(b"fake-image-bytes"),
            avatar_content_type="image/png",
            avatar_filename="logo.png",
        )

    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------------
# validación en la route
# ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_club_rejects_invalid_content_type():
    avatar = make_upload_file(b"no soy una imagen", "application/pdf")

    with pytest.raises(ClubValidationError):
        await create_club(
            db=AsyncMock(),
            name="Racing",
            primary_color="#FF0000",
            secondary_color="#0000FF",
            avatar=avatar,
            user_from_token=MagicMock(id="user-1"),
        )


@pytest.mark.asyncio
async def test_create_club_rejects_oversized_avatar():
    too_big = b"a" * (2 * 1024 * 1024 + 1)
    avatar = make_upload_file(too_big, "image/png")

    with pytest.raises(ClubValidationError):
        await create_club(
            db=AsyncMock(),
            name="Racing",
            primary_color="#FF0000",
            secondary_color="#0000FF",
            avatar=avatar,
            user_from_token=MagicMock(id="user-1"),
        )


@pytest.mark.asyncio
async def test_create_club_accepts_valid_avatar_and_calls_service():
    avatar = make_upload_file(b"bytes de una imagen chica", "image/png")

    fake_club = MagicMock(
        id="club-1",
        avatar_url="http://minio/futbot-uploads/avatars/x.png",
        primary_color="#FF0000",
        secondary_color="#0000FF",
    )
    fake_club.name = "Racing"

    with patch(
        "futbot_server.api.routes.clubs.create_club_service",
        new=AsyncMock(return_value=fake_club),
    ) as mock_service:
        response = await create_club(
            db=AsyncMock(),
            name="Racing",
            primary_color="#FF0000",
            secondary_color="#0000FF",
            avatar=avatar,
            user_from_token=MagicMock(id="user-1"),
        )

    mock_service.assert_called_once()
    assert response.avatar_url == "http://minio/futbot-uploads/avatars/x.png"
