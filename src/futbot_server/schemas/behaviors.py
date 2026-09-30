from pydantic import BaseModel, ConfigDict, Field


class NewBehaviorUpdate(BaseModel):
    name: str = Field(
        ...,  # Campo obligatorio
        min_length=2,
        max_length=30,
    )

    type: str | None = Field(
        default=None,
        examples=["defensive", "offensive", "balanced"],
    )

    code: str = Field(
        ...,  # Campo obligatorio
        min_length=2,
    )


class BehaviorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    name: str = Field(
        ...,  # Campo obligatorio
        min_length=2,
        max_length=30,
    )

    type: str | None = Field(
        default=None,
        examples=["defensive", "offensive", "balanced"],
    )

    code: str = Field(
        ...,  # Campo obligatorio
        min_length=2,
    )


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
    type: str | None = Field(
        default=None,
        examples=["defensive", "offensive", "balanced"],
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
