from typing import Any

import pytest

from futbot_server.services.sandbox.engine import CANCHA_ANCHO, CANCHA_LARGO
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator


@pytest.fixture
def partido_completo_state() -> dict[str, Any]:
    return {
        "match_time": 0.0,
        "score": {"home": 0, "away": 0},
        "ball": {"position": [CANCHA_LARGO / 2, CANCHA_ANCHO / 2], "velocity": [0.0, 0.0]},
        "goals": {"home": [0.0, CANCHA_ANCHO / 2], "away": [CANCHA_LARGO, CANCHA_ANCHO / 2]},
        "players": {
            "bot-home": {
                "team": "home",
                "position": [400.0, 300.0],
                "cooldown": 0,
                "pacss": {"speed": 80, "control": 80, "power": 80, "agility": 80},
            },
            "bot-away": {
                "team": "away",
                "position": [600.0, 300.0],
                "cooldown": 0,
                "pacss": {"speed": 50, "control": 50, "power": 50, "agility": 50},
            },
        },
    }


@pytest.mark.asyncio
async def test_simulacion_partido_completo(partido_completo_state):
    # Script muy básico: el bot 'home' corre hacia la pelota y patea al arco rival
    script_bot_home = """
bx, by = get_ball_position()
gx, gy = get_goal_position(False)  # Arco rival

if has_ball(get_own_id()):
    shoot(gx, gy, 100, False)
else:
    move(bx, by)
"""
    # El bot 'away' se queda quieto
    script_bot_away = "pass"

    bot_scripts = {"bot-home": script_bot_home, "bot-away": script_bot_away}

    # Instanciamos el orquestador (usando "duracion" en vez de duration_seconds)
    # Haremos un partido corto de 2 segundos reales a 30 TPS = 60 ticks
    orchestrator = MatchOrchestrator(partido_completo_state, bot_scripts, tps=30, duracion=10)

    # 1. Anulamos las pausas para que el test de integración corra de corrido
    orchestrator.pausas = {}

    # 3. Corremos la simulación
    await orchestrator.run()

    # 4. Validamos que el loop finalizó correctamente ("terminado" y "tick_actual")
    assert orchestrator.terminado is True
    assert orchestrator.tick_actual == 300  # 2 segundos * 30 tps

    # 5. Validamos lógica de negocio: el bot 'home' debería haber metido al menos un gol
    # ya que le dimos stats altos (speed 80), fue directo a la pelota y pateó al arco.
    assert partido_completo_state["score"]["home"] > 0
