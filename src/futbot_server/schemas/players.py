from pydantic import BaseModel, ConfigDict, Field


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


class PaginationMeta(BaseModel):
    totalItems: int = Field(
        ...,
        ge=0,
        examples=[45],
    )
    itemCount: int = Field(
        ...,
        ge=0,
        examples=[10],
    )
    itemsPerPage: int = Field(
        ...,
        ge=1,
        examples=[10],
    )
    totalPages: int = Field(
        ...,
        ge=0,
        examples=[5],
    )
    currentPage: int = Field(
        ...,
        ge=1,
        examples=[1],
    )


class PlayerSearchResponse(BaseModel):
    items: list[PlayerResponse]
    total_pages: int = Field(serialization_alias="totalPages")
