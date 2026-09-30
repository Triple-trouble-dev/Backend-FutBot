from pydantic import BaseModel, Field


class PacssSchema(BaseModel):
    power: int
    agility: int
    control: int
    speed: int
    strength: int


# Se corresponden con los datos de respuesta en la API
class PlayerResponse(BaseModel):
    id: str
    name: str
    number: int
    pacss: PacssSchema
    # Solo se completa si quien consulta es el dueño del club.
    # Si es None, la ruta lo omite de la respuesta con response_model_exclude_none.
    behavior_id: str | None = Field(default=None)


class PlayerListResponse(BaseModel):
    players: list[PlayerResponse]
    totalPages: int
