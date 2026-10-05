import math
import random
from typing import Any

# Constantes Fisicas
CANCHA_LARGO = 1000.0
CANCHA_ANCHO = 600.0
FRICCION = 0.98
PELOTA_RADIO = 5.0
JUGADOR_RADIO = 10.0


class Engine:
    def __init__(self, match_state: dict[str, Any]):
        self.state = match_state

    def process_tick(self, actions: dict[str, dict[str, Any]]) -> None:
        self._cooldowns()
        self._process_acciones(actions)
        self._resolve_collisions()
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

        dx, dy = tx - px, ty - py
        dist = math.hypot(dx, dy)

        if dist == 0:
            return

        speed_attr = player["pacss"].get("speed", 20)
        max_speed = 2.0 + (speed_attr * 0.05)
        move_dist = min(dist, max_speed)

        player["position"][0] += (dx / dist) * move_dist
        player["position"][1] += (dy / dist) * move_dist

        player["position"][0] = max(
            JUGADOR_RADIO, min(CANCHA_LARGO - JUGADOR_RADIO, player["position"][0])
        )
        player["position"][1] = max(
            JUGADOR_RADIO, min(CANCHA_ANCHO - JUGADOR_RADIO, player["position"][1])
        )

    def _resolve_collisions(self) -> None:
        """Sistema de colisión simple: empuja a los jugadores si se enciman."""
        players = list(self.state["players"].values())
        min_dist = JUGADOR_RADIO * 2.0  # Diámetro de colisión

        for i in range(len(players)):
            for j in range(i + 1, len(players)):
                p1, p2 = players[i], players[j]

                dx = p2["position"][0] - p1["position"][0]
                dy = p2["position"][1] - p1["position"][1]
                dist = math.hypot(dx, dy)

                if dist < min_dist:
                    # Si están exactamente en el mismo punto (dist=0),
                    # forzamos un vector de escape aleatorio
                    if dist == 0:
                        dx, dy = random.uniform(-1, 1), random.uniform(-1, 1)
                        dist = math.hypot(dx, dy) or 1.0

                    # Calcular cuánto se están superponiendo
                    overlap = min_dist - dist

                    # Normalizar vector y repartir el empuje a medias
                    push_x = (dx / dist) * (overlap / 2.0)
                    push_y = (dy / dist) * (overlap / 2.0)

                    # Alejar a ambos jugadores
                    p1["position"][0] -= push_x
                    p1["position"][1] -= push_y
                    p2["position"][0] += push_x
                    p2["position"][1] += push_y

    def _handle_shoot(
        self, player: dict[str, Any], target: list[float], power: int, auto: bool
    ) -> None:
        px, py = player["position"]
        bx, by = self.state["ball"]["position"]

        dist_to_ball = math.hypot(bx - px, by - py)

        control_attr = player["pacss"].get("control", 20)
        control_radius = 15.0 + (control_attr * 0.1)

        if dist_to_ball > control_radius:
            return

        tx, ty = target
        dx, dy = tx - bx, ty - by
        dist_to_target = math.hypot(dx, dy)

        if dist_to_target == 0:
            return

        # Aleatoriedad del tiro (basado en Power vs Strength)
        power_attr = player["pacss"].get("power", 20)
        strength_attr = player["pacss"].get("strength", 20)

        diff = abs(power_attr - strength_attr)
        max_deviation_rad = math.radians(diff * 0.4)
        error_angle = random.uniform(-max_deviation_rad, max_deviation_rad)

        norm_dx, norm_dy = dx / dist_to_target, dy / dist_to_target
        cos_a, sin_a = math.cos(error_angle), math.sin(error_angle)

        dir_x = (norm_dx * cos_a) - (norm_dy * sin_a)
        dir_y = (norm_dx * sin_a) + (norm_dy * cos_a)

        max_shoot_force = 10.0 + (power_attr * 0.2)

        if auto:
            friction_factor = 0.1
            required_force = dist_to_target * friction_factor
            shoot_force = min(required_force, max_shoot_force)
        else:
            clamped_power = max(0, min(power, 100))
            shoot_force = max_shoot_force * (clamped_power / 100.0)

        self.state["ball"]["velocity"][0] = dir_x * shoot_force
        self.state["ball"]["velocity"][1] = dir_y * shoot_force

        agility_attr = player["pacss"].get("agility", 20)
        player["cooldown"] = max(1, 15 - int(agility_attr * 0.1))

    def _update_pelota(self) -> None:
        ball = self.state["ball"]
        bx, by = ball["position"]
        vx, vy = ball["velocity"]

        bx += vx
        by += vy

        # Factor de error en el rebote (ej. 15% de desviación max)
        bounce_error = 0.15

        if bx <= PELOTA_RADIO or bx >= CANCHA_LARGO - PELOTA_RADIO:
            vx *= -1
            bx = max(PELOTA_RADIO, min(CANCHA_LARGO - PELOTA_RADIO, bx))
            vy += vx * random.uniform(-bounce_error, bounce_error)

        if by <= PELOTA_RADIO or by >= CANCHA_ANCHO - PELOTA_RADIO:
            vy *= -1
            by = max(PELOTA_RADIO, min(CANCHA_ANCHO - PELOTA_RADIO, by))
            vx += vy * random.uniform(-bounce_error, bounce_error)

        if math.hypot(vx, vy) < 0.1:
            vx, vy = 0.0, 0.0
        else:
            vx *= FRICCION
            vy *= FRICCION

        ball["position"] = [bx, by]
        ball["velocity"] = [vx, vy]
