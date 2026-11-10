from pydantic import BaseModel, ConfigDict, Field


class BehaviorCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="Nombre del comportamiento")
    code: str = Field(..., min_length=1, description="Código fuente del script (Python)")


class BehaviorResponse(BehaviorCreate):
    id: str
    club_id: str

    model_config = ConfigDict(from_attributes=True)


class DTBehaviorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    club_id: str
    code: str = Field(..., min_length=1, description="Código fuente del script (Python)")


class PlayerBehaviorAssign(BaseModel):
    behavior_id: str = Field(..., description="UUID del comportamiento a asignar")


class BehaviorResponseItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str | int = Field(
        ...,
        examples=["b828a2a1-1234-5678-90ab-cdef12345678", 1],
    )
    name: str = Field(
        ...,
        examples=["Defense 1"],
    )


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


class PaginatedBehaviorResponse(BaseModel):
    data: list[BehaviorResponseItem]
    meta: PaginationMeta


class BehaviorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    code: str | None = Field(default=None)
