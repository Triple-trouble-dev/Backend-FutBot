from typing import Any

from pydantic import BaseModel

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
}
"""


class MatchCreatePayload(BaseModel):
    players: dict[str, dict[str, Any]]
    scripts: dict[str, str]
    duracion: int
