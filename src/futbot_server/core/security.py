import re                           #regular expreison
import os
import jwt                          #deco de tokens
from pwdlib import PasswordHash
from datetime import datetime, timedelta, timezone

SECRET_KEY = os.getenv("JWT_SECRET_KEY")
ALGORITHM = os.getenv("JWT_ALGORITHM")
ACCESS_TOKEN_EXPIRE_MINUTES = os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES")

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
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    return  jwt.encode({"sub": user_id, "exp": expire}, SECRET_KEY, algorithm=ALGORITHM)

def decode_access_token (token: str) -> str:
    payload = jwt.decode(token, SECRET_KEY, algorithms=ALGORITHM)
    return payload["sub"]
