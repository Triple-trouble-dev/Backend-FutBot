from typing import Any

import pytest

# Asegúrate de ajustar las importaciones según la estructura real de tu proyecto
from futbot_server.services.sandbox.context import DTContext
from futbot_server.services.sandbox.evaluator import run_dt_script
from futbot_server.services.sandbox.livematch import MatchController
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator


@pytest.fixture
def mock_match_state() -> dict[str, Any]:
    return {
        "match_time": 10.0,
        "score": {"home": 2, "away": 1},
        "ball": {"position": [500.0, 300.0], "velocity": [0.0, 0.0]},
        "players": {
            "bot_home_1": {"team": "home", "position": [200.0, 300.0]},
            "bot_home_2": {"team": "home", "position": [250.0, 400.0]},
            "bot_away_1": {"team": "away", "position": [800.0, 300.0]},
        },
        "goals": {"home": [0.0, 300.0], "away": [1000.0, 300.0]},
    }


# ==========================================
# 1. TESTS DE DTContext (Lógica y Permisos)
# ==========================================


def test_dt_context_getters(mock_match_state):
    ctx = DTContext("home", mock_match_state)

    assert ctx.get_team() == "home"
    assert ctx.get_match_time() == 10.0
    assert ctx.get_score() == {"home": 2, "away": 1}
    assert ctx.get_ball_position() == [500.0, 300.0]

    # Probar filtro de equipo
    all_players = ctx.get_players_ids(own_team_only=False)
    assert len(all_players) == 3
    assert "bot_away_1" in all_players

    own_players = ctx.get_players_ids(own_team_only=True)
    assert len(own_players) == 2
    assert "bot_away_1" not in own_players


def test_dt_context_change_behavior_own_player(mock_match_state):
    ctx = DTContext("home", mock_match_state)
    ctx.change_behavior("bot_home_1", "nuevo_script_aqui")

    assert len(ctx.behavior_changes) == 1
    assert ctx.behavior_changes[0]["bot_id"] == "bot_home_1"
    assert ctx.behavior_changes[0]["new_script"] == "nuevo_script_aqui"


def test_dt_context_change_behavior_enemy_player_rejected(mock_match_state):
    ctx = DTContext("home", mock_match_state)
    # Intenta cambiar a un rival
    ctx.change_behavior("bot_away_1", "script_malicioso")

    # La lista debe permanecer vacía
    assert len(ctx.behavior_changes) == 0


def test_dt_context_substitute_own_player(mock_match_state):
    ctx = DTContext("away", mock_match_state)
    ctx.substitute_player("bot_away_1", "bot_away_nuevo", {"speed": 50}, "script_nuevo")

    assert len(ctx.substitutions) == 1
    assert ctx.substitutions[0]["out_id"] == "bot_away_1"
    assert ctx.substitutions[0]["in_id"] == "bot_away_nuevo"
    assert ctx.substitutions[0]["in_data"]["pacss"]["speed"] == 50


def test_dt_context_substitute_enemy_player_rejected(mock_match_state):
    ctx = DTContext("away", mock_match_state)
    # Intenta sacar a un jugador de "home"
    ctx.substitute_player("bot_home_1", "bot_away_nuevo", {}, "script")

    # La lista debe permanecer vacía
    assert len(ctx.substitutions) == 0


# ==========================================
# 2. TESTS DE Evaluator (Seguridad y Sandbox)
# ==========================================


def test_run_dt_script_valid(mock_match_state):
    # Un script de DT normal
    code = """
if get_match_time() > 5.0:
    change_behavior("bot_home_1", "agresivo")
    substitute_player("bot_home_2", "bot_home_3", {"power": 99}, "defensivo")
"""
    actions = run_dt_script(code, "home", mock_match_state)

    assert len(actions["behavior_changes"]) == 1
    assert actions["behavior_changes"][0]["bot_id"] == "bot_home_1"

    assert len(actions["substitutions"]) == 1
    assert actions["substitutions"][0]["in_id"] == "bot_home_3"


def test_run_dt_script_prevent_loops(mock_match_state):
    # Un script malicioso con bucle
    code = """
while True:
    pass
"""
    actions = run_dt_script(code, "home", mock_match_state)
    # Debe ser atrapado por CheckNoLoop y devolver listas vacías sin crashear
    assert actions == {"substitutions": [], "behavior_changes": []}


def test_run_dt_script_prevent_illegal_imports(mock_match_state):
    # Intento de importar OS
    code = """
import os
os.system("echo hack")
"""
    actions = run_dt_script(code, "home", mock_match_state)
    # Debe ser atrapado por Restrictor y devolver listas vacías
    assert actions == {"substitutions": [], "behavior_changes": []}


# ==========================================
# 3. TESTS DE Orchestrator y Callbacks
# ==========================================


def test_orchestrator_process_dts_and_callbacks(mock_match_state):
    code_home = 'change_behavior("bot_home_1", "test_script")'
    dt_scripts = {"home": code_home}

    orchestrator = MatchOrchestrator(
        match_state=mock_match_state,
        bot_scripts={},
        dt_scripts=dt_scripts,
        tps=30,
        duracion=10,
        con_pausas=False,
    )

    # Mock de la lista de callbacks para rastrear si se llaman
    behavior_calls = []

    def mock_behavior_callback(bot_id, new_script):
        behavior_calls.append((bot_id, new_script))

    orchestrator.en_dt_behavior.append(mock_behavior_callback)

    # 1. Probar que si el DT está apagado por defecto, no se dispara el callback
    orchestrator._process_dts()
    assert len(behavior_calls) == 0

    # 2. Encender el DT y probar de nuevo
    orchestrator.toggle_dt("home", True)
    orchestrator._process_dts()

    assert len(behavior_calls) == 1
    assert behavior_calls[0] == ("bot_home_1", "test_script")


# ==========================================
# 4. TESTS DE LiveMatch (Controlador)
# ==========================================


def test_match_controller_dt_integration(mock_match_state):
    orchestrator = MatchOrchestrator(mock_match_state, {}, dt_scripts={})
    controller = MatchController(orchestrator)

    # Verificamos que las suscripciones se hicieron correctamente
    assert controller.handle_substitute_player in orchestrator.en_dt_sub
    assert controller.handle_change_behavior in orchestrator.en_dt_behavior


def test_match_controller_toggle_dt(mock_match_state):
    orchestrator = MatchOrchestrator(mock_match_state, {}, dt_scripts={})
    controller = MatchController(orchestrator)

    # Inicialmente apagado
    assert orchestrator.dts_active.get("home", False) is False

    # Llamamos al manejador del controlador como si viniera del WebSocket
    controller.handle_toggle_dt("home", True)
    assert orchestrator.dts_active["home"] is True

    # Apagamos
    controller.handle_toggle_dt("home", False)
    assert orchestrator.dts_active["home"] is False
