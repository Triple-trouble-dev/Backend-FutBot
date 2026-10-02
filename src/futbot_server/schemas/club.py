from pydantic import BaseModel, ConfigDict, Field, model_validator

HEX_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"  # Que hacepto como color


# Datos que envía el cliente al crear un club (POST /clubs).
# Si algún dato no cumple las validaciones, Pydantic responde 422 automáticamente.
class ClubCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(..., min_length=2, max_length=18)
    primary_color: str = Field(..., pattern=HEX_COLOR_PATTERN)
    secondary_color: str = Field(..., pattern=HEX_COLOR_PATTERN)


class ClubCreateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    avatar_url: str
    primary_color: str
    secondary_color: str


# -----------------------------------------------------------
# Crear jugador ---------------------------------------------
# -----------------------------------------------------------
# Input del cliente.
class PlayerCreateRequest(BaseModel):
    name: str = Field(max_length=30)
    number: int
    power: int = Field(ge=20, le=100)
    agility: int = Field(ge=20, le=100)
    control: int = Field(ge=20, le=100)
    speed: int = Field(ge=20, le=100)
    strength: int = Field(ge=20, le=100)

    @model_validator(mode="after")
    def check_sum_pacss(self) -> "PlayerCreateRequest":
        check_sum = self.power + self.agility + self.control + self.speed + self.strength
        if check_sum != 300:
            raise ValueError("La suma de PACSS debe ser exactamente 300")
        return self


# Retorno al cliente.
class PlayerCreateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    club_id: str
    behavior_id: str | None
    name: str
    number: int
    power: int
    agility: int
    control: int
    speed: int
    strength: int
    is_active: bool


# -----------------------------------------------------------
# Obtener lineup club ---------------------------------------
# -----------------------------------------------------------
class LineupStarterResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order: int


class GetLineupResponse(BaseModel):
    # se construir armando un diccionario a mano, no desde un objeto único.
    # ie nunca vamos a hacer .formation .starters, etc
    formation: str  # en la bbdd sale como positions
    starters: list[LineupStarterResponse]
    substitutes: list[str]
