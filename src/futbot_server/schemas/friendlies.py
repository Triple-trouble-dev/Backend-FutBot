from datetime import datetime

from pydantic import BaseModel, Field


class FriendlyStarter(BaseModel):
    id: str
    order: int = Field(..., ge=1, le=3, description="Orden del 1 al 3")


class FriendlyLineup(BaseModel):
    formation: str = Field(..., examples=["1-1-1"])
    starters: list[FriendlyStarter]
    substitutes: list[str]


class FriendlyCreateRequest(BaseModel):
    opponent_id: str = Field(..., description="ID del usuario rival")
    lineup: FriendlyLineup


class FriendlyCreateResponse(BaseModel):
    id: str
    sender_id: str
    opponent_id: str
    status: str
    sender_lineup_id: str
    created_at: datetime
