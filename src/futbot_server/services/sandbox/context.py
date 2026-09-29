from typing import Any, cast


class BotContext:
    def __init__(self, bot_id: str, match_state: dict[str, Any]):
        self.bot_id = bot_id
        self.match_state = match_state
        # Cola secuencial donde se guardan las primitivas de acción
        self.actions: list[dict[str, Any]] = []

    # Primitivas de Acción (Encolan operaciones)
    def move(self, dx: float, dy: float) -> None:
        self.actions.append({"type": "move", "dx": float(dx), "dy": float(dy)})

    def shoot(self, dx: float, dy: float, power: int, auto: bool) -> None:
        self.actions.append(
            {
                "type": "shoot",
                "dx": float(dx),
                "dy": float(dy),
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
        # Envolvemos en bool() para garantizar el tipo de retorno a Mypy
        return bool(self.match_state["ball"]["owner_id"] == p)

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
