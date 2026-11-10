import asyncio
import time
from collections.abc import Callable
from typing import Any

from .engine import CANCHA_ANCHO, CANCHA_LARGO, PELOTA_RADIO, Engine
from .evaluator import run_dt_script, run_script


class MatchOrchestrator:
    def __init__(
        self,
        match_state: dict[str, Any],
        bot_scripts: dict[str, str],
        dt_scripts: dict[str, str] | None = None,
        tps: int = 30,
        duracion: int = 300,
        duracion_pausas: float = 30.0,
        penales: bool = False,
        con_pausas: bool = True,
    ):

        self.PATEADOR_SCRIPT = """
        mi_id = get_own_id()

        if has_ball(mi_id):
            bx, by = get_ball_position()
            gx, gy = get_goal_position(False)

            tiempo = get_match_time()
            entropia = int((tiempo * 137) + (bx * 19) + (by * 7))
            rand_val = entropia % 100

            offset_y = (rand_val / 99.0) * 140.0 - 70.0
            target_y = gy + offset_y

            fuerza = 40 + (entropia % 61)

            dx = gx - bx
            dy = target_y - by

            shoot(dx, dy, int(fuerza), False)
        """

        self.ARQUERO_SCRIPT = """
        mi_id = get_own_id()
        mx, my = position(mi_id)
        bx, by = get_ball_position()

        distancia_x = abs(bx - mx)

        if distancia_x < 125.0:
            tiempo = get_match_time()
            entropia = int((tiempo * 331) + (bx * 11) + (by * 3))
            decision = entropia % 100

            dx = 0.0
            dy = 0.0

            if decision < 40:
                dy = -100.0
            elif decision < 80:
                dy = 100.0
            else:
                dx = 30.0 if mx < bx else -30.0
                dy = 0.0

            prob_error = (entropia * 7) % 100
            if prob_error < 15:
                dy = dy * -1.5

            move(dx, dy)
        """

        self.state = match_state
        self.bot_scripts = bot_scripts
        self.engine = Engine(self.state)
        self.dt_scripts = dt_scripts or {}
        self.dts_active: dict[str, bool] = {"home": False, "away": False}
        self.penales: bool = penales
        self.fase = "TIEMPO_REGULAR"
        self.state.setdefault("penalties_score", {"home": 0, "away": 0})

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

        # Callbacks para el DT
        self.en_dt_sub: list[Callable[[str, str, str], None]] = []
        self.en_dt_behavior: list[Callable[[str, str], None]] = []

        # Variables para Penales
        self.penales_tiro_actual = 0  # Cuenta hasta 5 tiros por equipo
        self.penales_equipo_actual = "home"
        self.penales_ticks_tiro = 0
        self.penales_max_ticks = self.tps * 12  # 12 segundos máximo por penal
        self.arquero_home = ""
        self.arquero_away = ""
        self.pateadores_home: list[str] = []
        self.pateadores_away: list[str] = []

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
                    self._process_dts()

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
                        self.dts_active = {"home": False, "away": False}
                        self._activar_pausa("INICIO_PENALES")
                    else:
                        self.terminado = True
                        break

            elif self.fase == "PREVIA_PENALES":
                self._setup_penales_roles()
                self._preparar_tiro_penal()
                self.fase = "PENALES"

            elif self.fase == "PENALES":
                # Filtramos las acciones para que solo ejecuten el pateador y el arquero activos
                acciones_tick = {}
                for bot_id, code in self.bot_scripts.items():
                    if self.state["players"][bot_id]["position"][0] < 0:
                        continue
                    bot_action_list = run_script(code, bot_id, self.state)
                    if bot_action_list:
                        acciones_tick[bot_id] = bot_action_list[-1]
                self.engine.process_tick(acciones_tick)
                self.penales_ticks_tiro += 1
                self._emit_state()

                # --- Lógica de validación del penal ---

                bx, by = self.state["ball"]["position"]
                gol = None
                # Verificamos si la pelota entró en el arco correspondiente
                if self.arco_y_min <= by <= self.arco_y_max:
                    if bx <= PELOTA_RADIO and self.penales_equipo_actual == "away":
                        gol = "away"
                    elif bx >= CANCHA_LARGO - PELOTA_RADIO and self.penales_equipo_actual == "home":
                        gol = "home"
                tiro_terminado = False
                # Si hay gol, se suma al marcador global y termina el tiro
                if gol:
                    self.state["penalties_score"][gol] += 1

                    tiro_terminado = True

                # Si pasan 10 segundos (10 * ticks por segundo) sin gol, es fallo y termina el tiro
                elif self.penales_ticks_tiro >= 10 * self.tps:
                    tiro_terminado = True
                if tiro_terminado:
                    self.penales_tiro_actual += 1
                    self.penales_equipo_actual = (
                        "away" if self.penales_equipo_actual == "home" else "home"
                    )

                    if self.penales_tiro_actual >= 10:
                        # Evaluamos la muerte súbita usando el score de penales
                        penales_home = self.state["penalties_score"]["home"]
                        penales_away = self.state["penalties_score"]["away"]

                        if self.penales_tiro_actual % 2 == 0 and penales_home != penales_away:
                            self.terminado = True
                            break
                        else:
                            self._preparar_tiro_penal()
                    else:
                        self._preparar_tiro_penal()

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

        # resetamos pelota, jugadores y cooldowns
        self.state["ball"]["position"] = [CANCHA_LARGO / 2.0, CANCHA_ANCHO / 2.0]
        self.state["ball"]["velocity"] = [0.0, 0.0]

        for pid, player in self.state["players"].items():
            player["position"] = list(self.pos_iniciales[pid])
            player["cooldown"] = 0

    def _setup_penales_roles(self) -> None:
        home_players = [pid for pid, p in self.state["players"].items() if p["team"] == "home"]
        away_players = [pid for pid, p in self.state["players"].items() if p["team"] == "away"]

        # El primer jugador es el arquero, el resto patea
        self.arquero_home = home_players[0]
        self.pateadores_home = home_players[1:] if len(home_players) > 1 else home_players

        self.arquero_away = away_players[0]
        self.pateadores_away = away_players[1:] if len(away_players) > 1 else away_players

    def _preparar_tiro_penal(self) -> None:
        # Mover a todos los jugadores fuera de la cancha temporalmente
        espaciado = 0.0
        for p in self.state["players"].values():
            p["position"] = [-100.0, -100.0 - espaciado]
            p["cooldown"] = 0
            espaciado += 25.0  # Los separamos por más del diámetro de colisión (20.0)

        self.state["ball"]["velocity"] = [0.0, 0.0]
        self.penales_ticks_tiro = 0

        # Identificar y posicionar dependiendo de quién patea
        if self.penales_equipo_actual == "home":
            arquero_id = self.arquero_away
            pateador_id = self.pateadores_home[self.penales_tiro_actual % len(self.pateadores_home)]

            arquero = self.state["players"][arquero_id]
            pateador = self.state["players"][pateador_id]

            # Patea Home hacia el arco Away (derecha)
            arquero["position"] = [CANCHA_LARGO - 20.0, CANCHA_ANCHO / 2.0]
            pateador["position"] = [CANCHA_LARGO - 160.0, CANCHA_ANCHO / 2.0]
            self.state["ball"]["position"] = [CANCHA_LARGO - 150.0, CANCHA_ANCHO / 2.0]
        else:
            arquero_id = self.arquero_home
            pateador_id = self.pateadores_away[self.penales_tiro_actual % len(self.pateadores_away)]

            arquero = self.state["players"][arquero_id]
            pateador = self.state["players"][pateador_id]

            # Patea Away hacia el arco Home (izquierda)
            arquero["position"] = [20.0, CANCHA_ANCHO / 2.0]
            pateador["position"] = [160.0, CANCHA_ANCHO / 2.0]
            self.state["ball"]["position"] = [150.0, CANCHA_ANCHO / 2.0]

        # Inyectar los comportamientos custom para el arquero y pateador de este turno
        self.bot_scripts[arquero_id] = self.ARQUERO_SCRIPT
        self.bot_scripts[pateador_id] = self.PATEADOR_SCRIPT

    def toggle_dt(self, team: str, active: bool) -> None:
        """Prende o apaga el DT sin perder su código original."""
        self.dts_active[team] = active

    def _process_dts(self) -> None:
        """Evalúa los scripts de los DT y despacha sus acciones."""
        for team, code in self.dt_scripts.items():
            # Si el DT de este equipo está apagado, lo salteamos ahorrando CPU
            if not self.dts_active.get(team, False):
                continue

            # Ejecutamos el sandbox del DT
            dt_actions = run_dt_script(code, team, self.state)

            for sub in dt_actions.get("substitutions", []):
                for sub_cb in self.en_dt_sub:
                    sub_cb(team, sub["out_id"], sub["in_id"])

            for beh in dt_actions.get("behavior_changes", []):
                for beh_cb in self.en_dt_behavior:
                    beh_cb(beh["bot_id"], beh["behavior_name"])

    def set_dt_script(self, team: str, script: str | None) -> None:
        """Habilita (actualiza el código) o deshabilita (elimina) el DT de un equipo."""
        if script:
            self.dt_scripts[team] = script
        else:
            # Si recibe None o string vacío, eliminamos la key para no procesarlo
            self.dt_scripts.pop(team, None)

    # antes seteaba solo como pausado = false
    def resume(self) -> None:
        self._finalizar_pausa()
