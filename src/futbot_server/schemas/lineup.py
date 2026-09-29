from pydantic import BaseModel, Field


class StarterPlayerSchema(BaseModel):
    id: str
    order: int = Field(..., ge=1, le=3, description="Orden del 1 al 3")


class LineupUpdate(BaseModel):
    formation: str = Field(..., examples=["1-1-1"])
    starters: list[StarterPlayerSchema]
    substitutes: list[str]


class LineupResponse(BaseModel):
    formation: str
    starters: list[StarterPlayerSchema]
    substitutes: list[str]
