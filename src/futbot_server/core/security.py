import hmac
import random
import re  # regular expreison
import uuid  # para la blcklist
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import jwt  # deco de tokens
from fastapi import Depends
from pwdlib import PasswordHash
from redis.asyncio import Redis

from futbot_server.core.config import settings

SECRET_KEY = settings.jwt_secret_key
ALGORITHM = settings.jwt_algorithm
ACCESS_TOKEN_EXPIRE_MINUTES = settings.access_token_expire_minutes


# ------------------------------------
# Cliente y Dependencia Redis --------
# ------------------------------------
redis_client = Redis.from_url(settings.redis_url)


async def get_redis_session() -> AsyncGenerator[Redis, None]:
    try:
        yield redis_client
    finally:
        pass


RedisDep = Annotated[Redis, Depends(get_redis_session)]

# ------------------------------------
# Utils de hasheo --------------------
# ------------------------------------
password_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def validate_password_strength(password: str) -> None:
    if len(password) < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres")
    if not re.search(r"[A-Z]", password):
        raise ValueError("La contraseña debe tener al menos una mayúscula")
    if not re.search(r"\d", password):
        raise ValueError("La contraseña debe tener al menos un número")


def verify_password(password: str, password_hash: str) -> bool:
    return password_hasher.verify(password, password_hash)


# ------------------------------------
# Utils de token ---------------------
# ------------------------------------
def create_access_token(user_id: str) -> str:
    expire = datetime.now(UTC) + timedelta(minutes=float(ACCESS_TOKEN_EXPIRE_MINUTES))
    return jwt.encode(
        {"sub": user_id, "jti": str(uuid.uuid4()), "exp": expire}, SECRET_KEY, algorithm=ALGORITHM
    )


def decode_access_token(token: str) -> dict[str, Any]:
    payload = jwt.decode(token, SECRET_KEY, algorithms=ALGORITHM)
    return payload


# ----------------------------------
# Utils de blacklist ---------------
# ----------------------------------
async def blacklist_token(redis: Redis, payload: dict[str, Any]) -> None:
    exp = payload["exp"]
    ttl = int(exp - datetime.now(UTC).timestamp())
    if ttl > 0:
        await redis.set(f"blacklist:{payload['jti']}", "1", ex=ttl)


async def is_token_blacklisted(redis: Redis, jti: str) -> bool:
    return await redis.exists(f"blacklist:{jti}") == 1


# ----------------------------------
# Utils de OTP ---------------------
# ----------------------------------


def generate_verification_code() -> str:
    return f"{random.randint(0, 999999):06d}"


async def save_register_code(redis: Redis, user_id: str, code: str) -> None:
    # Expira en 15 minutos (900 segundos)
    await redis.set(f"otp:register:{user_id}", code, ex=900)


async def validate_register_code(redis: Redis, user_id: str, code_input: str) -> bool:
    key = f"otp:register:{user_id}"
    stored_code = await redis.get(key)

    if stored_code is None:
        return False

    if isinstance(stored_code, bytes):
        stored_code = stored_code.decode()

    if hmac.compare_digest(stored_code, code_input):
        await redis.delete(key)
        return True

    return False


async def save_password_reset_code(redis: Redis, email: str, code: str) -> None:
    # Expira en 15 minutos (900 segundos)
    await redis.set(f"otp:reset:{email}", code, ex=900)


async def validate_password_reset_code(redis: Redis, email: str, code_input: str) -> bool:
    key = f"otp:reset:{email}"
    stored_code = await redis.get(key)

    if stored_code is None:
        return False

    if isinstance(stored_code, bytes):
        stored_code = stored_code.decode()

    if hmac.compare_digest(stored_code, code_input):
        await redis.delete(key)
        return True

    return False
