from pydantic import BaseModel, Field, field_validator

from futbot_server.core.security import validate_password_strength


# Input del cliente.
class UserRegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=30)
    email: str = Field(min_length=7, max_length=320)
    password: str = Field(min_length=8)

    # Si falla, Pydantic levanta esto como error 422 automáticamente.
    # Si se hace en service, FastApi interpreta como 500.
    def check_password_strength(cls, value: str) -> str:
        validate_password_strength(value)
        return value

    check_password_strength = field_validator("password")(check_password_strength)


class UserLoginRequest(BaseModel):
    username: str = Field(min_length=2, max_length=30)
    password: str = Field(min_length=8)


# Retorno al cliente.
class AuthResponse(BaseModel):
    is_verified: bool
    email: str | None
    token: str


class PasswordResetRequest(BaseModel):
    email: str = Field(min_length=7, max_length=320)


class PasswordResetConfirmRequest(BaseModel):
    email: str = Field(min_length=7, max_length=320)
    code: str
    password: str = Field(min_length=8)
