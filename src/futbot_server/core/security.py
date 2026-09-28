import re                           #regular expreison
import os
import jwt                          #deco de tokens
import uuid                         #para la blcklist

from redis.asyncio import Redis
from pwdlib import PasswordHash
from futbot_server.core.config import settings
from datetime import datetime, timedelta, timezone

SECRET_KEY = settings.jwt_secret_key
ALGORITHM = settings.jwt_algorithm
ACCESS_TOKEN_EXPIRE_MINUTES = settings.access_token_expire_minutes

# -----------------------------------------------------------------------------------------------------
# Utils de hasheo -------------------------------------------------------------------------------------
# -----------------------------------------------------------------------------------------------------
password_hasher = PasswordHash.recommended()

def hash_password (password: str) -> str:
    return password_hasher.hash(password)

def validate_password_strength(password: str) -> None:
    if len(password) < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres")
    if not re.search(r"[A-Z]", password):
        raise ValueError("La contraseña debe tener al menos una mayúscula")
    if not re.search(r"\d", password):
        raise ValueError("La contraseña debe tener al menos un número")

def verify_password (password: str, password_hash:str) -> bool:
    return password_hasher.verify(password, password_hash)

# -----------------------------------------------------------------------------------------------------
# Utils de token --------------------------------------------------------------------------------------
# -----------------------------------------------------------------------------------------------------
def create_access_token (user_id: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=float(ACCESS_TOKEN_EXPIRE_MINUTES))
    return  jwt.encode({"sub": user_id, "jti": str(uuid.uuid4()), "exp": expire}, SECRET_KEY, algorithm=ALGORITHM)

def decode_access_token (token: str) -> dict:
    payload = jwt.decode(token, SECRET_KEY, algorithms=ALGORITHM)
    return payload

# -----------------------------------------------------------------------------------------------------
# Utils de blacklist -----------------------------------------------------------------------------------
# -----------------------------------------------------------------------------------------------------
async def blacklist_token(redis: Redis, payload: dict) -> None:
    exp = payload["exp"]
    ttl = int(exp - datetime.now(timezone.utc).timestamp())
    if ttl > 0:                                                 
        await redis.set(f"blacklist:{payload['jti']}", "1", ex=ttl)

async def is_token_blacklisted(redis: Redis, jti: str) -> bool:
    return await redis.exists(f"blacklist:{jti}") == 1