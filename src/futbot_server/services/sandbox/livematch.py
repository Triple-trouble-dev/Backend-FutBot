import asyncio
import json
import logging
import time
from collections.abc import Coroutine
from typing import Any

from fastapi import WebSocket
from fastapi.websockets import WebSocketState

# Cosas que se pueden ver: limite de cambios, actualmente en 3
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator

logger = logging.getLogger(__name__)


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
        self._dt_behavior_tasks: dict[str, asyncio.Task[None]] = {}
        self._dt_behavior_names: dict[str, str] = {}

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
        payload = self.get_current_match_state(event_name="tick_update")
        self._fire_event(self.ws_manager.broadcast(payload))

    def on_goal(self, team: str, score: dict[str, int]) -> None:
        self._fire_event(
            self.ws_manager.broadcast({"event": "goal", "scoring_team": team, "new_score": score})
        )

    async def connect_client(self, websocket: WebSocket) -> None:
        """Conecta al cliente y le envía inmediatamente el estado actual del partido."""
        await self.ws_manager.connect(websocket)
        initial_state = self.get_current_match_state(event_name="initial_state")
        await websocket.send_text(json.dumps(initial_state))

    def get_current_match_state(self, event_name: str) -> dict[str, Any]:
        """Genera el esquema estándar del partido incluyendo metadatos de pausa y estado global."""
        state = self.orchestrator.state

        pending_subs: dict[str, dict[str, Any] | None] = {}
        for team in ["home", "away"]:
            sub = self.subs_queue.get(team)
            if sub:
                pending_subs[team] = {"out_id": sub["out_id"], "in_id": sub["in_id"]}
            else:
                pending_subs[team] = None

        payload = {
            "event": event_name,
            "time": state.get("match_time", 0),
            "score": state.get("score", {"home": 0, "away": 0}),
            "penalties_score": state.get("penalties_score"),
            "ball": state["ball"]["position"] if "ball" in state else [0, 0],
            "players": {
                pid: {"position": p["position"], "behaviour_id": p.get("behaviour_id")}
                for pid, p in state.get("players", {}).items()
            },
            "pending_substitutions": pending_subs,
            "is_paused": self.orchestrator.pausado,
            "match_status": "finished" if self.orchestrator.terminado else "ongoing",
            "dts_active": self.orchestrator.dts_active,
        }

        # Inyecta campos exclusivos si el partido está pausado
        if self.orchestrator.pausado and self.orchestrator.pausa_actual:
            payload["reason"] = self.orchestrator.pausa_actual
            if self.orchestrator.inicio_pausa_real:
                transcurrido = time.perf_counter() - self.orchestrator.inicio_pausa_real
                payload["pause_time_remaining"] = max(
                    0.0, self.orchestrator.duracion_pausas - transcurrido
                )
                payload["pause_duration"] = self.orchestrator.duracion_pausas

        return payload

    def on_pause(self, reason: str, en_pausa: bool) -> None:
        if en_pausa:
            payload = self.get_current_match_state(event_name="match_pause")
            payload["reason"] = reason
            self._fire_event(self.ws_manager.broadcast(payload))
        else:
            substitutions = self._process_substitutions()
            payload = self.get_current_match_state(event_name="match_pause_ended")
            payload["news_lineups"] = substitutions
            payload["reason"] = reason
            self._fire_event(self.ws_manager.broadcast(payload))

    def _process_substitutions(self) -> list[dict[str, Any]]:
        news_lineups: list[dict[str, Any]] = []
        is_pre_penales = self.orchestrator.fase == "PREVIA_PENALES"

        for team in ["home", "away"]:
            sub = self.subs_queue[team]
            if sub and (self.subs_count[team] < 3 or is_pre_penales):
                out_id = str(sub["out_id"])
                in_id = str(sub["in_id"])
                in_data = sub.get("in_data")

                state = self.orchestrator.state

                if out_id in state["players"]:
                    pos = state["players"][out_id]["position"]

                    # EVALUAR ORIGEN
                    if in_data:
                        # 1. FLUJO USUARIO (Data enviada por WS)
                        pacss_entrante = in_data.get("pacss", {})
                        script_entrante = in_data.get("script", "move(0, 0)")
                        behaviour_id_entrante = in_data.get("script_id")  # O la key que uses
                    else:
                        # 2. FLUJO DT (Buscar en DB)
                        from futbot_server.models.player import Player

                        async def fetch_suplente(target_id: str) -> Player:
                            from futbot_server.core.database import AsyncSessionLocal
                            from futbot_server.services.players import get_players_by_id_internal

                            async with AsyncSessionLocal() as db:
                                return await get_players_by_id_internal(db, target_id)

                        try:
                            loop = asyncio.get_running_loop()
                            suplente_db = loop.run_until_complete(fetch_suplente(in_id))
                        except RuntimeError:
                            suplente_db = asyncio.run(fetch_suplente(in_id))

                        pacss_entrante = {
                            "power": suplente_db.power,
                            "agility": suplente_db.agility,
                            "control": suplente_db.control,
                            "speed": suplente_db.speed,
                            "strength": suplente_db.strength,
                        }
                        if suplente_db.behavior:
                            script_entrante = suplente_db.behavior.code
                            behaviour_id_entrante = suplente_db.behavior.id
                        else:
                            script_entrante = "move(0, 0)"
                            behaviour_id_entrante = None

                    # APLICAR CAMBIOS
                    del state["players"][out_id]
                    if out_id in self.orchestrator.pos_iniciales:
                        del self.orchestrator.pos_iniciales[out_id]
                    if out_id in self.orchestrator.bot_scripts:
                        del self.orchestrator.bot_scripts[out_id]

                    state["players"][in_id] = {
                        "team": team,
                        "position": pos,
                        "cooldown": 0,
                        "pacss": pacss_entrante,
                        "behaviour_id": behaviour_id_entrante,
                    }
                    self.orchestrator.pos_iniciales[in_id] = list(pos)
                    self.orchestrator.bot_scripts[in_id] = script_entrante

                    if not is_pre_penales:
                        self.subs_count[team] += 1

                    subs_remain = "ilimitados" if is_pre_penales else 3 - self.subs_count[team]

                    news_lineups.append(
                        {
                            "team": team,
                            "out_id": out_id,
                            "in_id": in_id,
                            "position": list(pos),
                            "subs_remaining": subs_remain,
                        }
                    )

            self.subs_queue[team] = None
        return news_lineups

    def handle_change_behavior(
        self,
        bot_id: str,
        behavior_name: str | None = None,
        new_script: str | None = None,
        script_id: int | None = None,
    ) -> None:
        # 1. FLUJO USUARIO: Llega la data cruda por WebSocket
        if new_script is not None:
            if bot_id in self.orchestrator.bot_scripts:
                self.orchestrator.bot_scripts[bot_id] = new_script
                if script_id is not None:
                    self.orchestrator.state["players"][bot_id]["behaviour_id"] = script_id
            return

        # 2. FLUJO DT: Solo llega el nombre, buscamos en DB
        if not behavior_name:
            return

        from futbot_server.models.behavior import Behavior

        player = self.orchestrator.state.get("players", {}).get(bot_id)
        if not player:
            return

        team = player["team"]
        club_id = self.orchestrator.state.get("club_ids", {}).get(team)
        if not club_id:
            logger.error("No se encontró el club del equipo %s para el DT", team)
            return

        if self._dt_behavior_names.get(bot_id) == behavior_name:
            return

        pending_task = self._dt_behavior_tasks.get(bot_id)
        if pending_task and not pending_task.done():
            return

        async def apply_behavior() -> None:
            from futbot_server.core.database import AsyncSessionLocal
            from futbot_server.services.behaviors import get_behavior_by_name_internal

            async with AsyncSessionLocal() as db:
                behavior_db: Behavior | None = await get_behavior_by_name_internal(
                    db, club_id, behavior_name
                )

            if not behavior_db:
                logger.warning(
                    "No se encontró el comportamiento %r para el club %s",
                    behavior_name,
                    club_id,
                )
                return

            if bot_id in self.orchestrator.bot_scripts:
                self.orchestrator.bot_scripts[bot_id] = behavior_db.code
                self.orchestrator.state["players"][bot_id]["behaviour_id"] = behavior_db.id
                self._dt_behavior_names[bot_id] = behavior_name

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(apply_behavior())
        else:
            task = loop.create_task(apply_behavior())
            self._dt_behavior_tasks[bot_id] = task

            def log_task_error(done_task: asyncio.Task[None]) -> None:
                self._dt_behavior_tasks.pop(bot_id, None)
                if not done_task.cancelled() and done_task.exception():
                    logger.error(
                        "Error aplicando comportamiento DT %r al jugador %s",
                        behavior_name,
                        bot_id,
                        exc_info=done_task.exception(),
                    )

            task.add_done_callback(log_task_error)

    def handle_substitute_player(
        self, team: str, out_id: str, in_id: str, in_data: dict[str, Any] | None = None
    ) -> None:
        is_pre_penales = self.orchestrator.fase == "PREVIA_PENALES"
        if (self.subs_count[team] < 3 or is_pre_penales) and self.subs_queue[team] is None:
            self.subs_queue[team] = {"out_id": out_id, "in_id": in_id, "in_data": in_data}

    def handle_resume(self) -> None:
        self._fire_event(self.ws_manager.broadcast({"event": "match_resume"}))
        self.orchestrator.resume()

    def handle_toggle_dt(self, team: str, active: bool) -> None:
        """Alterna el estado del DT (prendido/apagado)."""
        self.orchestrator.toggle_dt(team, active)
