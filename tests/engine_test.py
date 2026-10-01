import math
from typing import Any
from unittest.mock import MagicMock

import pytest

from futbot_server.services.sandbox.engine import CANCHA_LARGO, PELOTA_RADIO, Engine

# Asumimos que aquí está importada la clase Engine y sus constantes.


@pytest.fixture
def base_state() -> dict[str, Any]:
    """Estado base de la partida para inicializar los tests."""
    return {
        "ball": {"position": [500.0, 300.0], "velocity": [0.0, 0.0]},
        "players": {
            "p1": {
                "position": [495.0, 300.0],  # A 5 unidades de la pelota (dentro del control_radius)
                "cooldown": 0,
                "pacss": {"speed": 20, "control": 20, "power": 20, "agility": 20},
            },
            "p2": {
                "position": [100.0, 100.0],  # Lejos de la pelota
                "cooldown": 0,
                "pacss": {"speed": 80, "control": 20, "power": 20, "agility": 20},
            },
        },
    }


def test_orden_estricto_de_invocacion(base_state):
    engine = Engine(base_state)

    actions = {
        "p2": {"type": "move", "target": [150.0, 150.0]},
        "p1": {"type": "shoot", "target": [1000.0, 300.0], "power": 100, "auto": False},
    }

    # Interceptamos los manejadores para registrar en qué orden son llamados
    execution_order = []
    engine._handle_move = MagicMock(side_effect=lambda *args: execution_order.append("move_p2"))
    engine._handle_shoot = MagicMock(side_effect=lambda *args: execution_order.append("shoot_p1"))

    engine.process_tick(actions)

    assert execution_order == [
        "move_p2",
        "shoot_p1",
    ], "Las acciones no se ejecutaron en el orden del diccionario."


def test_peed_afecta_distancia(base_state):
    # P1 tendrá poca velocidad y P2 mucha velocidad
    base_state["players"]["p1"]["pacss"]["speed"] = 10
    base_state["players"]["p2"]["pacss"]["speed"] = 90

    engine = Engine(base_state)

    # Ambos intentan moverse a un punto muy lejano para asegurar que usen su max_speed
    actions = {
        "p1": {"type": "move", "target": [1000.0, 1000.0]},
        "p2": {"type": "move", "target": [1000.0, 1000.0]},
    }

    pos_p1_inicial = list(base_state["players"]["p1"]["position"])
    pos_p2_inicial = list(base_state["players"]["p2"]["position"])

    engine.process_tick(actions)

    pos_p1_final = base_state["players"]["p1"]["position"]
    pos_p2_final = base_state["players"]["p2"]["position"]

    dist_p1 = math.hypot(pos_p1_final[0] - pos_p1_inicial[0], pos_p1_final[1] - pos_p1_inicial[1])
    dist_p2 = math.hypot(pos_p2_final[0] - pos_p2_inicial[0], pos_p2_final[1] - pos_p2_inicial[1])

    assert (
        dist_p2 > dist_p1
    ), "El jugador con Speed=90 debe recorrer más distancia que el de Speed=10."

    # Verificación matemática exacta según la fórmula: 2.0 + (speed * 0.05)
    assert math.isclose(
        dist_p1, 2.0 + (10 * 0.05)
    ), "La distancia de P1 no coincide con la fórmula."
    assert math.isclose(
        dist_p2, 2.0 + (90 * 0.05)
    ), "La distancia de P2 no coincide con la fórmula."


def test_shoot_sin_pelota_no_crashea(base_state):
    engine = Engine(base_state)

    # p2 está en [100, 100] y la pelota en [500, 300], muy por encima de su control_radius
    actions = {"p2": {"type": "shoot", "target": [1000.0, 300.0], "power": 100, "auto": False}}

    try:
        engine.process_tick(actions)
    except Exception as e:
        pytest.fail(f"El juego crasheó al intentar patear sin estar cerca de la pelota: {e}")

    # Validamos que la acción fue ignorada y no alteró la pelota ni le dio cooldown al jugador
    assert base_state["ball"]["velocity"] == [0.0, 0.0], "La pelota no debe adquirir velocidad."
    assert (
        base_state["players"]["p2"]["cooldown"] == 0
    ), "No se debe aplicar cooldown por un disparo fallido."


def test_disparo_exitoso_asigna_velocidad_y_cooldown(base_state):
    """Verifica que un disparo válido modifica la velocidad y penaliza con cooldown."""
    engine = Engine(base_state)

    # p1 está al lado de la pelota
    actions = {"p1": {"type": "shoot", "target": [1000.0, 300.0], "power": 100, "auto": False}}

    engine.process_tick(actions)

    # La pelota debe tener velocidad en el eje X (ya que disparamos de [500,300] a [1000,300])
    vx, vy = base_state["ball"]["velocity"]
    assert vx > 0.0, "La pelota debe moverse hacia la derecha."
    assert vy == 0.0, "La pelota no debe tener velocidad en Y."

    # El jugador debe recibir cooldown (Base 15 - agility*0.1) -> 15 - 2 = 13
    assert base_state["players"]["p1"]["cooldown"] == 13


def test_reduccion_cooldown_y_bloqueo_de_accion(base_state):
    base_state["players"]["p1"]["cooldown"] = 2
    engine = Engine(base_state)

    actions = {"p1": {"type": "move", "target": [500.0, 500.0]}}

    pos_inicial = list(base_state["players"]["p1"]["position"])

    # Tick 1: Cooldown baja de 2 a 1, la acción se ignora
    engine.process_tick(actions)
    assert base_state["players"]["p1"]["cooldown"] == 1
    assert (
        base_state["players"]["p1"]["position"] == pos_inicial
    ), "El jugador no debe moverse estando en cooldown."

    # Tick 2: Cooldown baja de 1 a 0, la acción se ejecuta
    engine.process_tick(actions)
    assert base_state["players"]["p1"]["cooldown"] == 0
    # Verificamos que la posición cambió porque el cooldown expiró
    assert (
        base_state["players"]["p1"]["position"] != pos_inicial
    ), "El jugador DEBE poder moverse ahora que su cooldown es 0."


def test_rebote_pelota_en_paredes(base_state):
    """Verifica que la pelota invierte su velocidad al tocar los bordes."""
    # Situamos la pelota al borde derecho y le damos velocidad hacia afuera

    base_state["ball"]["position"] = [CANCHA_LARGO - PELOTA_RADIO - 1, 300.0]
    base_state["ball"]["velocity"] = [10.0, 0.0]

    engine = Engine(base_state)
    engine._update_pelota()

    vx, _ = base_state["ball"]["velocity"]
    px, _ = base_state["ball"]["position"]

    assert vx < 0, "La velocidad en X debe invertirse tras chocar con la pared."
    assert px <= CANCHA_LARGO - PELOTA_RADIO, "La pelota debe reposicionarse dentro de la cancha."
