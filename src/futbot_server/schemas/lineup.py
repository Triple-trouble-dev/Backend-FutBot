from pydantic import BaseModel, ConfigDict, Field


class StarterPlayerSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    order: int = Field(..., ge=1, le=3, description="Orden del 1 al 3")


class LineupSchema(BaseModel):
    formation: str = Field(..., examples=["1-1-1"])
    starters: list[StarterPlayerSchema]
    substitutes: list[str]
