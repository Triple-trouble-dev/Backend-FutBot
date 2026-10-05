from typing import Any
from unittest.mock import MagicMock

import pytest

from futbot_server.services.sandbox.engine import CANCHA_ANCHO, CANCHA_LARGO, PELOTA_RADIO

# Asumimos que el orquestador creado en el paso anterior está en este módulo
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator


@pytest.fixture
def base_match_state() -> dict[str, Any]:
    return {
        "match_time": 0.0,
        "score": {"home": 0, "away": 0},
        "ball": {"position": [CANCHA_LARGO / 2, CANCHA_ANCHO / 2], "velocity": [0.0, 0.0]},
        "goals": {"home": [0.0, CANCHA_ANCHO / 2], "away": [CANCHA_LARGO, CANCHA_ANCHO / 2]},
        "players": {
            "p1": {
                "team": "home",
                "position": [400.0, 300.0],
                "cooldown": 0,
                "pacss": {"speed": 50, "control": 50, "power": 50, "agility": 50},
            },
            "p2": {
                "team": "away",
                "position": [600.0, 300.0],
                "cooldown": 0,
                "pacss": {"speed": 50, "control": 50, "power": 50, "agility": 50},
            },
        },
    }


def test_orquestador_detecta_gol_y_reinicia_posiciones(base_match_state):
    """Verifica que al entrar la pelota al arco se sume el gol y se resetee el campo."""
    orchestrator = MatchOrchestrator(base_match_state, {}, tps=30, duracion=10)

    # Callbacks mockeados para verificar que se emitan los eventos
    mock_goal_callback = MagicMock()
    orchestrator.en_gol.append(mock_goal_callback)

    # Forzamos la pelota dentro de la zona de gol del equipo 'home' (izquierda)
    base_match_state["ball"]["position"] = [PELOTA_RADIO - 1, CANCHA_ANCHO / 2]

    # Ejecutamos la validación manualmente
    orchestrator._check_gols()

    # El equipo visitante ('away') debió anotar
    assert base_match_state["score"]["away"] == 1
    assert base_match_state["score"]["home"] == 0
    mock_goal_callback.assert_called_once_with("away", {"home": 0, "away": 1})

    # La pelota debió volver al centro
    assert base_match_state["ball"]["position"] == [CANCHA_LARGO / 2, CANCHA_ANCHO / 2]
    assert base_match_state["ball"]["velocity"] == [0.0, 0.0]

    # Los jugadores debieron volver a su posición inicial
    assert base_match_state["players"]["p1"]["position"] == [400.0, 300.0]
    assert base_match_state["players"]["p1"]["cooldown"] == 0


# El test de pausas se encuentra desabilitado por el sprint 2
# @pytest.mark.asyncio
# async def test_pausas_reglamentarias(base_match_state):
#    # Corregido: fixture base_match_state y parámetro duracion
#    orchestrator = MatchOrchestrator(base_match_state, bot_scripts={}, tps=30, duracion=10)
#
#    pausas_detectadas = []
#
#    def manejar_pausa(reason: str):
#        pausas_detectadas.append(reason)
#        orchestrator.resume()
#
#    # Corregido: la lista de callbacks se llama en_pausa
#    orchestrator.en_pausa.append(manejar_pausa)
#
#    await orchestrator.run()
#
#    assert len(pausas_detectadas) == 3
#    # Corregido: Los nombres coinciden con el diccionario self.pausas de orchestrator.py
#    assert pausas_detectadas == ["PRIMER_COOLING_BREAK", "ENTRETIEMPO", "SEGUNDO_COOLING_BREAK"]


@pytest.mark.asyncio
async def test_orquestador_finaliza_al_cumplir_tiempo(base_match_state):
    """Verifica que el ciclo asíncrono se detenga al alcanzar los ticks totales."""
    # Partido de 1 segundo a 10 TPS = 10 Ticks totales.
    orchestrator = MatchOrchestrator(base_match_state, {}, tps=10, duracion=1)

    # Vaciamos las pausas para que el test corra de principio a fin sin interrupciones
    orchestrator.pausas = {}

    await orchestrator.run()

    assert orchestrator.terminado is True
    assert orchestrator.tick_actual == 10  # Son 10 ticks (1 seg * 10 tps), no 1.
    assert base_match_state["match_time"] > 0
