from pydantic import BaseModel, ConfigDict, Field, model_validator

from futbot_server.models.enums import LeagueStatus, MatchStatus, MatchType
from futbot_server.schemas.match import AwayHelper, HomeHelper

HEX_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"  # Que hacepto como color


# Datos que envía el cliente al crear un club (POST /clubs).
# Si algún dato no cumple las validaciones, Pydantic responde 422 automáticamente.
class ClubCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(..., min_length=2, max_length=18)
    primary_color: str = Field(..., pattern=HEX_COLOR_PATTERN)
    secondary_color: str = Field(..., pattern=HEX_COLOR_PATTERN)


class ClubCreateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    avatar_url: str
    primary_color: str
    secondary_color: str


# ---------------------------
# Obtener detalle club ------
# ---------------------------
class ItemLeague(BaseModel):
    id: str
    name: str
    status: LeagueStatus


class ItemMatch(BaseModel):
    id: str
    status: MatchStatus
    home: HomeHelper
    away: AwayHelper


class GetClubResponse(ClubCreateResponse):
    matches_played: int
    wins: int
    draws: int
    losses: int
    goals_scored: int
    goals_conceded: int
    win_rate: float
    my_club: bool
    ranking_position: int | None
    leagues: list[ItemLeague]
    matches: list[ItemMatch]


# -----------------------------------------------------------
# Crear jugador ---------------------------------------------
# -----------------------------------------------------------
# Input del cliente.
class PlayerCreateRequest(BaseModel):
    name: str = Field(max_length=30)
    number: int
    power: int = Field(ge=20, le=100)
    agility: int = Field(ge=20, le=100)
    control: int = Field(ge=20, le=100)
    speed: int = Field(ge=20, le=100)
    strength: int = Field(ge=20, le=100)

    @model_validator(mode="after")
    def check_sum_pacss(self) -> "PlayerCreateRequest":
        check_sum = self.power + self.agility + self.control + self.speed + self.strength
        if check_sum != 300:
            raise ValueError("La suma de PACSS debe ser exactamente 300")
        return self


# Retorno al cliente.
class PlayerCreateResponse(BaseModel):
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


# Obtener historial de partidos de un club
class OpponentClub(BaseModel):
    id: str
    name: str
    avatar_url: str


class MatchResult(BaseModel):
    club_score: int
    opponent_score: int


class GetMatchHistoryItemResponse(BaseModel):
    match_id: str
    league_id: str | None
    league_name: str | None
    type: MatchType
    status: MatchStatus
    opponent_club: OpponentClub
    match_result: MatchResult | None


class PaginatedMatchHistoryResponse(BaseModel):
    items: list[GetMatchHistoryItemResponse]
    total_pages: int = Field(serialization_alias="totalPages")


# Output: 200 (OK: [{"id": "str", "league_id": "str (opt)",
# "league_name": "str (opt)", "type": "league|friendly",
# "status": "finished|scheduled|in_progress",
# "opponent_club": {"id": "str", "name": "str", "avatar_url": "str"},
# "result": {"club_score": "int", "opponent_score": "int"}}, ...])
# | 400 (Bad Request) | 401 (No autorizado) | 404 (No encontrado)
