import math
from typing import Any, cast


class BotContext:
    def __init__(self, bot_id: str, match_state: dict[str, Any]):
        self.bot_id = bot_id
        self.match_state = match_state
        # Cola secuencial donde se guardan las primitivas de acción
        self.actions: list[dict[str, Any]] = []

    def move(self, dx: float, dy: float) -> None:
        self.actions.append({"type": "move", "target": [float(dx), float(dy)]})

    def shoot(self, dx: float, dy: float, power: int, auto: bool) -> None:
        self.actions.append(
            {
                "type": "shoot",
                "target": [float(dx), float(dy)],
                "power": int(power),
                "auto": bool(auto),
            }
        )

    # Primitivas de Lectura (Getters)
    def get_own_id(self) -> str:
        return self.bot_id

    def position(self, p: str) -> list[float]:
        player = self.match_state["players"].get(p)
        if player:
            return cast(list[float], player["position"])
        return [0.0, 0.0]

    def has_ball(self, p: str) -> bool:
        player = self.match_state["players"].get(p)
        if not player:
            return False

        px, py = cast(list[float], player["position"])
        bx, by = cast(list[float], self.match_state["ball"]["position"])

        # Distancia entre el jugador y la pelota
        dist = math.hypot(bx - px, by - py)

        # PACSS: Control aumenta el radio de captura (Base = 15.0)
        control_attr = cast(int, player["pacss"].get("control", 20))
        control_radius = 15.0 + (control_attr * 0.1)

        return bool(dist <= control_radius)

    def get_players_ids(self) -> list[str]:
        return cast(list[str], list(self.match_state["players"].keys()))

    def on_team(self, p: str) -> bool:
        my_team = self.match_state["players"][self.bot_id]["team"]
        target = self.match_state["players"].get(p)
        return bool(target is not None and target["team"] == my_team)

    def get_ball_position(self) -> list[float]:
        return cast(list[float], self.match_state["ball"]["position"])

    def get_goal_position(self, own_goal: bool) -> list[float]:
        my_team = cast(str, self.match_state["players"][self.bot_id]["team"])
        if own_goal:
            return cast(list[float], self.match_state["goals"][my_team])
        opponent_team = "away" if my_team == "home" else "home"
        return cast(list[float], self.match_state["goals"][opponent_team])

    def get_match_time(self) -> float:
        return float(self.match_state["match_time"])

    def get_attributes(self, p: str) -> dict[str, int]:
        player = self.match_state["players"].get(p)
        if player:
            return cast(dict[str, int], player["pacss"])
        return {}

    def get_score(self) -> dict[str, int]:
        return cast(dict[str, int], self.match_state["score"])


class DTContext:
    def __init__(self, team: str, match_state: dict[str, Any]):
        self.team = team  # "home" o "away"
        self.match_state = match_state

        # Colas para las acciones específicas del DT
        self.substitutions: list[dict[str, Any]] = []
        self.behavior_changes: list[dict[str, Any]] = []

    # Primitivas de Acción del DT
    def substitute_player(self, out_id: str, in_id: str) -> None:
        """Solicita un cambio de jugador. Se encolará para el próximo parate."""
        player_out = self.match_state["players"].get(out_id)
        player_in = self.match_state.get("substitutes", {}).get(in_id)

        # Validamos que el jugador a sacar esté en cancha,
        # el entrante sea suplente, y ambos pertenezcan al equipo
        if (
            player_out
            and player_out["team"] == self.team
            and player_in
            and player_in["team"] == self.team
        ):
            self.substitutions.append({"out_id": out_id, "in_id": in_id})

    def get_attributes(self, p: str) -> dict[str, int]:
        player = self.match_state["players"].get(p)
        if player:
            return cast(dict[str, int], player["pacss"])
        return {}

    def change_behavior(self, bot_id: str, behavior_name: str) -> None:
        """Solicita el cambio de comportamiento usando su nombre."""
        player = self.match_state["players"].get(bot_id)
        if player and player["team"] == self.team:
            self.behavior_changes.append({"bot_id": bot_id, "behavior_name": behavior_name})

    # Primitivas de Lectura (Getters) - Comparte muchas con BotContext
    def get_team(self) -> str:
        return self.team

    def get_players_ids(self, own_team_only: bool = False) -> list[str]:
        if not own_team_only:
            return cast(list[str], list(self.match_state["players"].keys()))
        return [pid for pid, p in self.match_state["players"].items() if p["team"] == self.team]

    def get_match_time(self) -> float:
        return float(self.match_state["match_time"])

    def get_score(self) -> dict[str, int]:
        return cast(dict[str, int], self.match_state["score"])

    def get_ball_position(self) -> list[float]:
        return cast(list[float], self.match_state["ball"]["position"])

    def get_substitutes_ids(self) -> list[str]:
        return [
            pid
            for pid, p in self.match_state.get("substitutes", {}).items()
            if p["team"] == self.team
        ]
