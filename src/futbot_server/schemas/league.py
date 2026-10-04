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


class LineupStarterInput(BaseModel):
    id: str
    order: int


class LineupInput(BaseModel):
    formation: str
    starters: list[LineupStarterInput]
    substitutes: list[str]


class JoinLeagueRequest(BaseModel):
    password: str | None = None
    lineup: LineupInput


# POST /leagues/{id}/join
#
# Descripción:
# Une al usuario a una liga.
# Los jugadores deben tener un comportamiento asignado.
#
# Input:
# {
#     "password": "str (opt)",
#     "lineup": {...}
# }
#
# Output:
# 200 - OK
# 400 - Bad Request
# 401 - No autorizado / Contraseña incorrecta
# 404 - No encontrado
# 409 - Liga llena o ya empezó
# 422 - Lineup inválida o jugadores sin comportamiento
