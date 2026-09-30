from pydantic import BaseModel, ConfigDict, Field, model_validator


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
