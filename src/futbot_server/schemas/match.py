from typing import Any

from pydantic import BaseModel

from futbot_server.models.enums import MatchStatus, MatchType

# Ejemplo de la clase como json
"""
{
  "duracion": 300,
  "players": {
    "bot_home_1": {
      "team": "home",
      "position": [400.0, 300.0],
      "cooldown": 0,
      "pacss": {
        "speed": 60,
        "control": 60,
        "power": 60,
        "agility": 60,
        "strength": 60
      }
    },
    "bot_away_1": {
      "team": "away",
      "position": [600.0, 300.0],
      "cooldown": 0,
      "pacss": {
        "speed": 80,
        "control": 40,
        "power": 70,
        "agility": 50,
        "strength": 60
      }
    }
  },
  "scripts": {
    "bot_home_1": "bx, by = get_ball_position()\nmove(bx, by)",
    "bot_away_1": "gx, gy = get_goal_position(False)\nshoot(gx, gy, 100, False)"
  }
  ...
}
"""


class MatchCreatePayload(BaseModel):
    players: dict[str, dict[str, Any]]
    scripts: dict[str, str]
    duration: int
    type: MatchType
    league_id: str | None
    round: int | None
    home_club_id: str
    away_club_id: str
    home_lineup_id: str
    away_lineup_id: str


class BehaviorInMatch(BaseModel):
    id: str
    name: str
    code: str


class PACSSInMatch(BaseModel):
    speed: int
    control: int
    power: int
    agility: int
    strength: int


class StarterInMatch(BaseModel):
    id: str
    name: str
    number: int
    order: int
    behavior: BehaviorInMatch
    pacss: PACSSInMatch


class SubstituteInMatch(BaseModel):
    id: str
    name: str
    number: int
    behavior: BehaviorInMatch
    pacss: PACSSInMatch


class LineUpInMatch(BaseModel):
    formation: str
    starters: list[StarterInMatch]
    substitutes: list[SubstituteInMatch]


class HomeHelper(BaseModel):
    id: str
    name: str
    avatar_url: str
    score: int | None
    lineup: LineUpInMatch | None = None
    primary_color: str
    secondary_color: str


class AwayHelper(BaseModel):
    id: str
    name: str
    avatar_url: str
    score: int | None
    lineup: LineUpInMatch | None = None
    primary_color: str
    secondary_color: str


class MatchGetPayload(BaseModel):
    id: str
    league_id: str | None
    status: MatchStatus
    round: int
    duration: int
    match_time: float
    home: HomeHelper
    away: AwayHelper


# clase para guardar los puntos de cada partido y luego cargarlo en membership
class PointsFromMatch(BaseModel):
    points: int = 0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    goals_for: int = 0
    goals_against: int = 0
    penalty_goals_for: int = 0
    penalty_goals_agains: int = 0
