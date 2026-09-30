from pydantic import BaseModel, ConfigDict, Field

HEX_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"  # Que hacepto como color


# Datos que envía el cliente al crear un club (POST /clubs).
# Si algún dato no cumple las validaciones, Pydantic responde 422 automáticamente.
class ClubCreate(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True
    )  # Para quitar espacios sobrantes de los strings

    name: str = Field(
        ...,  # Campo obligatorio
        min_length=2,
        max_length=18,
    )

    avatar_url: str = Field(
        ...,
        min_length=1,
        max_length=500,
    )

    primary_color: str = Field(
        ...,
        pattern=HEX_COLOR_PATTERN,
    )

    secondary_color: str = Field(
        ...,
        pattern=HEX_COLOR_PATTERN,
    )


class ClubResponse(BaseModel):
    id: str
    owner_id: str
    name: str
    avatar_url: str
    primary_color: str
    secondary_color: str
    points: int
