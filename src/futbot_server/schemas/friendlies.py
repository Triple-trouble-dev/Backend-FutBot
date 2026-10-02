from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from futbot_server.models.enums import FriendlyStatus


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


class FriendlyOpponentClub(BaseModel):
    id: str
    name: str
    avatar_url: str


class FriendlyResult(BaseModel):
    user_score: int
    opponent_score: int


class FriendlyListItem(BaseModel):
    id: str
    opponent_club: FriendlyOpponentClub
    status: FriendlyStatus
    user_is_sender: bool
    result: FriendlyResult | None = None  # Es opcional en caso de que el partido no haya terminado


class FriendlyListResponse(BaseModel):
    items: list[FriendlyListItem]
    total_pages: int = Field(serialization_alias="totalPages")


class FriendlyListFilter(StrEnum):
    FINISHED = "finished"
    PENDING = "pending"


class FriendlyListDirection(StrEnum):
    SENT = "sent"
    RECEIVED = "received"
