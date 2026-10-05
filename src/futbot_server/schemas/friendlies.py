from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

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
    match_id: str | None = None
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


# ------------------------------------------
# Aceptar-rechazar amistoso ----------------
# ------------------------------------------
class LineupStarterInput(BaseModel):
    id: str
    order: int


class LineupInput(BaseModel):
    formation: str
    starters: list[LineupStarterInput]
    substitutes: list[str]


class ResolveFriendlyRequest(BaseModel):
    # Literal obliga a que sea "accepted" o "rejected"; cualquier otra cosa da 422
    status: Literal["accepted", "rejected"]
    lineup: LineupInput | None = None  # si no se manda lineup, se asume que es = None.

    @model_validator(mode="after")
    def check_lineup_required_if_accepted(self) -> "ResolveFriendlyRequest":
        if self.status == "accepted" and self.lineup is None:
            raise ValueError("Se requiere lineup cuando se acepta el amistoso")
        return self


class ResolveFriendlyResponse(BaseModel):
    id: str
    status: Literal["accepted", "rejected"]
    sender_id: str
    opponent_id: str
    match_id: str | None = (
        None  # Si o si se devuelve el match id ya que ahora se genera cuando se acepta
    )
