from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    error: str = Field(
        ...,
        description="Código identificador del error en mayúsculas",
        examples=["INVALID_CREDENTIALS", "CLUB_NOT_FOUND", "VALIDATION_ERROR"],
    )
    message: str = Field(
        ...,
        description="Descripción legible del error para mostrar al usuario",
        examples=["Credenciales inválidas", "El club solicitado no fue encontrado"],
    )


class HealthResponse(BaseModel):
    status: str = Field(default="ok", examples=["ok"])
