from pydantic import BaseModel

from futbot_server.models.enums import LeagueStatus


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


class LeagueItemResponse(BaseModel):
    id: str
    name: str
    min_teams: int
    max_teams: int
    current_teams: int
    match_duration: int
    is_private: bool
    status: LeagueStatus
