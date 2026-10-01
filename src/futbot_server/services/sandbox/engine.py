import math
from typing import Any

# Constantes Fisicas
CANCHA_LARGO = 1000.0
CANCHA_ANCHO = 600.0
FRICCION = 0.85
PELOTA_RADIO = 5.0
JUGADOR_RADIO = 10.0


class Engine:
    def __init__(self, match_state: dict[str, Any]):
        self.state = match_state

    def process_tick(self, actions: dict[str, dict[str, Any]]) -> None:
        self._cooldowns()
        self._process_acciones(actions)
        self._update_pelota()

    def _cooldowns(self) -> None:
        for player in self.state["players"].values():
            if player["cooldown"] > 0:
                player["cooldown"] -= 1

    def _process_acciones(self, actions: dict[str, dict[str, Any]]) -> None:
        for player_id, action in actions.items():
            player = self.state["players"].get(player_id)
            if not player or player["cooldown"] > 0:
                continue

            if action["type"] == "move":
                self._handle_move(player, action["target"])
            elif action["type"] == "shoot":
                self._handle_shoot(player, action["target"], action["power"], action["auto"])

    def _handle_move(self, player: dict[str, Any], target: list[float]) -> None:
        px, py = player["position"]
        tx, ty = target

        # Vector de dirección
        dx, dy = tx - px, ty - py
        dist = math.hypot(dx, dy)

        if dist == 0:
            return

        # PACSS: Speed define la distancia máxima por tick (Base = 2.0)
        speed_attr = player["pacss"].get("speed", 20)
        max_speed = 2.0 + (speed_attr * 0.05)

        # Si está cerca, se mueve exactamente al target. Si no, se mueve su max_speed
        move_dist = min(dist, max_speed)

        # Normalizar vector y multiplicar por la distancia a mover
        player["position"][0] += (dx / dist) * move_dist
        player["position"][1] += (dy / dist) * move_dist

        # Limitar al jugador dentro de la cancha
        player["position"][0] = max(
            JUGADOR_RADIO, min(CANCHA_LARGO - JUGADOR_RADIO, player["position"][0])
        )
        player["position"][1] = max(
            JUGADOR_RADIO, min(CANCHA_ANCHO - JUGADOR_RADIO, player["position"][1])
        )

    def _handle_shoot(
        self, player: dict[str, Any], target: list[float], power: int, auto: bool
    ) -> None:
        px, py = player["position"]
        bx, by = self.state["ball"]["position"]

        dist_to_ball = math.hypot(bx - px, by - py)

        # PACSS: Control (Radio de alcance)
        control_attr = player["pacss"].get("control", 20)
        control_radius = 15.0 + (control_attr * 0.1)

        # Si pateó pero no la tiene al alcance, ignoramos la acción
        if dist_to_ball > control_radius:
            return

        # Vector de disparo
        tx, ty = target
        dx, dy = tx - bx, ty - by
        dist_to_target = math.hypot(dx, dy)

        if dist_to_target == 0:
            return

        # PACSS: Power define la fuerza MÁXIMA inicial (velocidad) del tiro
        power_attr = player["pacss"].get("power", 20)
        max_shoot_force = 10.0 + (power_attr * 0.2)

        if auto:
            friction_factor = 0.1
            required_force = dist_to_target * friction_factor

            shoot_force = min(required_force, max_shoot_force)
        else:
            clamped_power = max(0, min(power, 100))  # Limitamos entre 0 y 100 por seguridad
            shoot_force = max_shoot_force * (clamped_power / 100.0)

        # Asignamos la nueva velocidad a la pelota
        self.state["ball"]["velocity"][0] = (dx / dist_to_target) * shoot_force
        self.state["ball"]["velocity"][1] = (dy / dist_to_target) * shoot_force

        # PACSS: Agility define el cooldown (penalidad por patear).
        # A más agilidad, menos ticks congelado. (Base = 15 ticks)
        agility_attr = player["pacss"].get("agility", 20)
        player["cooldown"] = max(1, 15 - int(agility_attr * 0.1))

    def _update_pelota(self) -> None:
        ball = self.state["ball"]
        bx, by = ball["position"]
        vx, vy = ball["velocity"]

        # Aplicar inercia
        bx += vx
        by += vy

        # Colisiones con las paredes (Rebotes básicos)
        if bx <= PELOTA_RADIO or bx >= CANCHA_LARGO - PELOTA_RADIO:
            vx *= -1  # Invertir eje X
            bx = max(PELOTA_RADIO, min(CANCHA_LARGO - PELOTA_RADIO, bx))

        if by <= PELOTA_RADIO or by >= CANCHA_ANCHO - PELOTA_RADIO:
            vy *= -1  # Invertir eje Y
            by = max(PELOTA_RADIO, min(CANCHA_ANCHO - PELOTA_RADIO, by))

        # Aplicar fricción (desaceleración progresiva)
        # Si la velocidad es casi 0, la clavamos en 0 para evitar cálculos microscópicos
        if math.hypot(vx, vy) < 0.1:
            vx, vy = 0.0, 0.0
        else:
            vx *= FRICCION
            vy *= FRICCION

        # Guardar estado actualizado
        ball["position"] = [bx, by]
        ball["velocity"] = [vx, vy]
