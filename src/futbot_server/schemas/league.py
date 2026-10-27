from pydantic import BaseModel, ConfigDict, Field, model_validator

from futbot_server.models.enums import LeagueStatus
from futbot_server.schemas.lineup import LineupSchema


class TeamDetailResponse(BaseModel):
    club_id: str
    name: str
    avatar_url: str


class LeagueDetailResponse(BaseModel):
    id: str
    name: str
    match_duration: int
    min_teams: int
    max_teams: int
    current_teams: int
    is_private: bool
    status: LeagueStatus
    host_club_id: str
    teams: list[TeamDetailResponse]
    decided_by_penalties: bool


class JoinLeagueRequest(BaseModel):
    password: str | None = None
    lineup: LineupSchema


class LeagueItemResponse(BaseModel):
    id: str
    name: str
    min_teams: int
    max_teams: int
    current_teams: int
    match_duration: int
    is_private: bool
    status: LeagueStatus
    decided_by_penalties: bool


# ------------------------------------
# Crear liga -------------------------
# ------------------------------------
class CreateLeagueRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    max_teams: int = Field(ge=2)
    min_teams: int = Field(ge=2)
    match_duration: int = Field(gt=0)
    is_private: bool = False
    password: str | None = None
    lineup: LineupSchema
    decided_by_penalties: bool = False  # default

    @model_validator(mode="after")
    def check_rules(self) -> "CreateLeagueRequest":
        if self.max_teams < self.min_teams:
            raise ValueError("max_teams debe ser mayor o igual a min_teams")
        if self.is_private and not self.password:
            raise ValueError("Se requiere password cuando la liga es privada")
        return self


class LeagueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    host_club_id: str
    min_teams: int
    max_teams: int
    match_duration: int
    is_private: bool
    status: str
    decided_by_penalties: bool
