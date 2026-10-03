from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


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
    lineup: LineupInput | None = None  # si no se manda lineup, se asume que es =None.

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
