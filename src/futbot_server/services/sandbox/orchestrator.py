import asyncio
import time
from collections.abc import Callable
from typing import Any

from .engine import CANCHA_ANCHO, CANCHA_LARGO, PELOTA_RADIO, Engine
from .evaluator import run_script


class MatchOrchestrator:
    def __init__(
        self,
        match_state: dict[str, Any],
        bot_scripts: dict[str, str],
        tps: int = 30,
        duracion: int = 300,
        duracion_pausas: float = 30.0,
        penales: bool = False,
        con_pausas: bool = True,
    ):
        self.state = match_state
        self.bot_scripts = bot_scripts
        self.engine = Engine(self.state)
        self.penales: bool = penales
        self.fase = "TIEMPO_REGULAR"

        # Tiempo
        self.tps = tps
        self.duracion_del_tick = 1.0 / tps
        self.ticks_totales = duracion * tps
        self.tick_actual = 0

        # Control
        self.pausado = False
        self.terminado = False
        self.pausa_actual: str | None = None
        self.inicio_pausa_real: float | None = None

        # Pausas - las 3 del mismo tamaño
        self.duracion_pausas = duracion_pausas
        if con_pausas:
            self.pausas: dict[Any, Any] = {
                self.ticks_totales // 4: "PRIMER_COOLING_BREAK",
                self.ticks_totales // 2: "ENTRETIEMPO",
                (self.ticks_totales * 3) // 4: "SEGUNDO_COOLING_BREAK",
            }
        else:
            self.pausas = {}

        # Arcos
        self.arco_y_min = (CANCHA_ANCHO / 2) - 75.0
        self.arco_y_max = (CANCHA_ANCHO / 2) + 75.0

        self.pos_iniciales = {
            pid: list(player["position"]) for pid, player in self.state["players"].items()
        }

        # Callbacks para la capa de WebSockets
        self.en_state_emit: list[Callable[[dict[str, Any]], None]] = []
        self.en_gol: list[Callable[[str, dict[str, int]], None]] = []
        self.en_pausa: list[Callable[[str, bool], None]] = []

    async def run(self) -> None:

        while not self.terminado:
            if self.pausado:
                self._check_fin_pausa()
                await asyncio.sleep(0.1)
                continue

            # Interesante: perf_counter por exactitud, viene de performance
            loop_start = time.perf_counter()

            if self.fase == "TIEMPO_REGULAR":
                if self.tick_actual < self.ticks_totales:
                    acciones_tick: dict[str, dict[str, Any]] = {}
                    for bot_id, code in self.bot_scripts.items():
                        bot_action_list = run_script(code, bot_id, self.state)
                        if bot_action_list:
                            acciones_tick[bot_id] = bot_action_list[-1]  # Diego

                    # Procesamos todas las acciones en el physics engine
                    self.engine.process_tick(acciones_tick)

                    self.tick_actual += 1
                    self.state["match_time"] = self.tick_actual / self.tps

                    self._check_gols()
                    self._emit_state()
                    self._check_pausas()

                else:
                    # Finalizó el tiempo regular
                    if self.penales and self.state["score"]["home"] == self.state["score"]["away"]:
                        self.fase = "PREVIA_PENALES"
                        self._activar_pausa("INICIO_PENALES")
                    else:
                        self.terminado = True
                        break

            elif self.fase == "PREVIA_PENALES":
                # Si entramos acá sin estar pausados, significa que los 30s de pausa terminaron
                self.fase = "PENALES"

            elif self.fase == "PENALES":
                # TO DO
                self.terminado = True
                break

            # Control de tiempo
            transcurrido = time.perf_counter() - loop_start
            sleep_time = self.duracion_del_tick - transcurrido

            if sleep_time > 0:
                await asyncio.sleep(sleep_time)
            else:
                await asyncio.sleep(0)

        self.terminado = True
        self._emit_state()

    def _check_gols(self) -> None:
        bx, by = self.state["ball"]["position"]

        if self.arco_y_min <= by <= self.arco_y_max:
            # En engine.py la pelota queda pinneada en PELOTA_RADIO si choca
            if bx <= PELOTA_RADIO:
                self._handle_gol("away")  # Asumiendo Home defiende izquierda
            elif bx >= CANCHA_LARGO - PELOTA_RADIO:
                self._handle_gol("home")

    def _handle_gol(self, gol: str) -> None:
        self.state["score"][gol] += 1

        # Resetamos la bola
        self.state["ball"]["position"] = [CANCHA_LARGO / 2.0, CANCHA_ANCHO / 2.0]
        self.state["ball"]["velocity"] = [0.0, 0.0]

        # Reposicionar jugadores y limpiar cooldowns
        for pid, player in self.state["players"].items():
            player["position"] = list(self.pos_iniciales[pid])
            player["cooldown"] = 0

        # Notificar
        for callback in self.en_gol:
            callback(gol, self.state["score"])

    def _emit_state(self) -> None:
        for callback in self.en_state_emit:
            callback(self.state)

    def _activar_pausa(self, razon: str) -> None:
        self.pausado = True
        self.pausa_actual = razon
        self.inicio_pausa_real = time.perf_counter()
        for callback in self.en_pausa:
            callback(razon, True)

    def _check_pausas(self) -> None:
        if self.tick_actual in self.pausas:
            razon = self.pausas[self.tick_actual]
            self._activar_pausa(razon)

    def _check_fin_pausa(self) -> None:
        if self.pausa_actual is None or self.inicio_pausa_real is None:
            return

        seg_actual = time.perf_counter()
        tiempo_transcurrido = seg_actual - self.inicio_pausa_real

        if tiempo_transcurrido >= self.duracion_pausas:
            self._finalizar_pausa()

    def _finalizar_pausa(self) -> None:
        if self.pausa_actual is None:
            return

        for callback in self.en_pausa:
            callback(self.pausa_actual, False)

        self.pausado = False
        self.pausa_actual = None
        self.inicio_pausa_real = None

    # antes seteaba solo como pausado = false
    def resume(self) -> None:
        self._finalizar_pausa()
