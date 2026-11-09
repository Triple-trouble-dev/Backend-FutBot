import asyncio
import json
import time
from collections.abc import Coroutine
from typing import Any

from fastapi import WebSocket
from fastapi.websockets import WebSocketState

from futbot_server.models import Behavior, Player
from futbot_server.services.players import get_players_by_id_internal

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

                state = self.orchestrator.state

                if out_id in state["players"]:
                    pos = state["players"][out_id]["position"]

                    async def fetch_suplente(target_id: str) -> Player:
                        from futbot_server.core.database import AsyncSessionLocal

                        async with AsyncSessionLocal() as db:
                            return await get_players_by_id_internal(db, target_id)

                    try:
                        loop = asyncio.get_running_loop()
                        suplente_db = loop.run_until_complete(fetch_suplente(in_id))
                    except RuntimeError:
                        suplente_db = asyncio.run(fetch_suplente(in_id))

                    # Mapeamos los datos de la DB al formato en memoria (PACSS)
                    pacss_entrante = {
                        "power": suplente_db.power,
                        "agility": suplente_db.agility,
                        "control": suplente_db.control,
                        "speed": suplente_db.speed,
                        "strength": suplente_db.strength,
                    }

                    # Extraemos el script del behavior (o fallback si no tiene)
                    if suplente_db.behavior:
                        script_entrante = suplente_db.behavior.code
                        behaviour_id_entrante = suplente_db.behavior.id
                    else:
                        script_entrante = "move(0, 0)"
                        behaviour_id_entrante = None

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

    def handle_change_behavior(self, bot_id: str, behavior_name: str) -> None:
        # IMPORTACIÓN LOCAL PARA EVITAR CIRCULAR IMPORT
        from futbot_server.services.behaviors import get_behavior_by_name_internal

        # Obtenemos el equipo del bot
        player = self.orchestrator.state.get("players", {}).get(bot_id)
        if not player:
            return

        team = player["team"]

        # Recuperamos el club_id. Deberás inyectarlo al crear el orchestrator
        # o tenerlo en el state. Asumiendo que está en el state:
        club_id = self.orchestrator.state.get("club_ids", {}).get(team)
        if not club_id:
            return

        async def fetch_behavior() -> Behavior | None:
            from futbot_server.core.database import AsyncSessionLocal

            async with AsyncSessionLocal() as db:
                return await get_behavior_by_name_internal(db, club_id, behavior_name)

        try:
            loop = asyncio.get_running_loop()
            behavior_db = loop.run_until_complete(fetch_behavior())
        except RuntimeError:
            behavior_db = asyncio.run(fetch_behavior())

        if behavior_db:
            new_script = behavior_db.code
            new_id = behavior_db.id

            # Aplicamos el cambio
            if bot_id in self.orchestrator.bot_scripts:
                self.orchestrator.bot_scripts[bot_id] = new_script
                self.orchestrator.state["players"][bot_id]["behaviour_id"] = new_id

    def handle_substitute_player(self, team: str, out_id: str, in_id: str) -> None:
        is_pre_penales = self.orchestrator.fase == "PREVIA_PENALES"
        if (self.subs_count[team] < 3 or is_pre_penales) and self.subs_queue[team] is None:
            self.subs_queue[team] = {"out_id": out_id, "in_id": in_id}

    def handle_resume(self) -> None:
        self._fire_event(self.ws_manager.broadcast({"event": "match_resume"}))
        self.orchestrator.resume()

    def handle_toggle_dt(self, team: str, active: bool) -> None:
        """Alterna el estado del DT (prendido/apagado)."""
        self.orchestrator.toggle_dt(team, active)
