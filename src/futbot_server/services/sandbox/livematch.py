import asyncio
import json
from collections.abc import Coroutine
from typing import Any

from fastapi import WebSocket
from fastapi.websockets import WebSocketState

# Cosas que se pueden ver: limite de cambios, actualmente en 3
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator


class ConnectionManager:
    def __init__(self) -> None:
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        if websocket.client_state == WebSocketState.CONNECTING:
            await websocket.accept()

        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict[str, Any]) -> None:
        msg_str = json.dumps(message)
        await asyncio.gather(
            *[connection.send_text(msg_str) for connection in self.active_connections],
            return_exceptions=True,
        )


class MatchController:
    def __init__(self, orchestrator: MatchOrchestrator) -> None:
        self.orchestrator = orchestrator
        self.ws_manager = ConnectionManager()

        # Tipamos explícitamente para que acepte diccionarios o None
        self.subs_queue: dict[str, dict[str, Any] | None] = {"home": None, "away": None}
        self.subs_count: dict[str, int] = {"home": 0, "away": 0}

        self.orchestrator.en_state_emit.append(self.on_tick_update)
        self.orchestrator.en_gol.append(self.on_goal)
        self.orchestrator.en_pausa.append(self.on_pause)

        self.orchestrator.en_dt_sub.append(self.handle_substitute_player)
        self.orchestrator.en_dt_behavior.append(self.handle_change_behavior)

    def _fire_event(self, coro: Coroutine[Any, Any, None]) -> None:
        """Despacha la tarea asíncrona de forma segura tanto en prod como en tests."""
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(coro)
        except RuntimeError:
            # Si no hay loop (como en pytest), lo ejecutamos sincrónicamente
            asyncio.run(coro)

    def on_tick_update(self, state: dict[str, Any]) -> None:
        payload = {
            "event": "tick_update",
            "time": state["match_time"],
            "score": state["score"],
            "penalties_score": state.get("penalties_score"),
            "ball": state["ball"]["position"],
            "players": {pid: p["position"] for pid, p in state["players"].items()},
        }
        self._fire_event(self.ws_manager.broadcast(payload))

    def on_goal(self, team: str, score: dict[str, int]) -> None:
        self._fire_event(
            self.ws_manager.broadcast({"event": "goal", "scoring_team": team, "new_score": score})
        )

    def on_pause(self, reason: str, en_pausa: bool) -> None:
        if en_pausa:
            self._fire_event(self.ws_manager.broadcast({"event": "match_pause", "reason": reason}))
        else:
            substitutions = self._process_substitutions()
            self._fire_event(
                self.ws_manager.broadcast(
                    {"event": "match_pause_ended", "reason": reason, "news_lineups": substitutions}
                )
            )

    def _process_substitutions(self) -> list[dict[str, Any]]:
        news_lineups: list[dict[str, Any]] = []

        for team in ["home", "away"]:
            sub = self.subs_queue[team]
            if sub and self.subs_count[team] < 3:
                out_id = str(sub["out_id"])
                in_id = str(sub["in_id"])
                in_data = dict(sub["data"])

                state = self.orchestrator.state

                if out_id in state["players"]:
                    pos = state["players"][out_id]["position"]

                    del state["players"][out_id]
                    if out_id in self.orchestrator.pos_iniciales:
                        del self.orchestrator.pos_iniciales[out_id]
                    if out_id in self.orchestrator.bot_scripts:
                        del self.orchestrator.bot_scripts[out_id]

                    state["players"][in_id] = {
                        "team": team,
                        "position": pos,
                        "cooldown": 0,
                        "pacss": in_data["pacss"],
                    }
                    self.orchestrator.pos_iniciales[in_id] = list(pos)
                    self.orchestrator.bot_scripts[in_id] = in_data["script"]

                    self.subs_count[team] += 1

                    news_lineups.append(
                        {
                            "team": team,
                            "out_id": out_id,
                            "in_id": in_id,
                            "position": list(pos),
                            "subs_remaining": 3 - self.subs_count[team],
                        }
                    )

            self.subs_queue[team] = None
        return news_lineups

    def handle_change_behavior(self, bot_id: str, new_script: str) -> None:
        if bot_id in self.orchestrator.bot_scripts:  # Esto NO comprueba ownership del bot
            self.orchestrator.bot_scripts[bot_id] = new_script

    def handle_substitute_player(
        self, team: str, out_id: str, in_id: str, in_data: dict[str, Any]
    ) -> None:
        if self.subs_count[team] < 3 and self.subs_queue[team] is None:
            self.subs_queue[team] = {"out_id": out_id, "in_id": in_id, "data": in_data}

    def handle_resume(self) -> None:
        self._fire_event(self.ws_manager.broadcast({"event": "match_resume"}))
        self.orchestrator.resume()

    def handle_toggle_dt(self, team: str, active: bool) -> None:
        """Alterna el estado del DT (prendido/apagado)."""
        self.orchestrator.toggle_dt(team, active)
