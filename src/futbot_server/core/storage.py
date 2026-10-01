import uuid
from typing import BinaryIO

import aioboto3

from futbot_server.core.config import settings

ALLOWED_CONTENT_TYPES = {"image/png", "image/jpeg", "image/webp"}
MAX_AVATAR_SIZE_BYTES = 2 * 1024 * 1024  # 2 MB


async def upload_avatar(file: BinaryIO, content_type: str, original_filename: str) -> str:
    extension = original_filename.rsplit(".", 1)[-1].lower() if "." in original_filename else "png"
    key = f"avatars/{uuid.uuid4()}.{extension}"

    session = aioboto3.Session()
    async with session.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
    ) as s3:
        await s3.upload_fileobj(
            file,
            settings.s3_bucket_name,
            key,
            ExtraArgs={"ContentType": content_type},
        )

    return f"{settings.s3_public_url_base}/{key}"
