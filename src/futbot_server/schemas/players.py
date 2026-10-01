from pydantic import BaseModel, ConfigDict


class PlayerBehaviorUpdateRequest(BaseModel):
    behavior_id: str


class PlayerResponse(BaseModel):
    # Permite construir este schema desde un objeto Player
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
