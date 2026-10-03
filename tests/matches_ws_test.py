import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.websockets import WebSocketDisconnect

from futbot_server.api.routes.matches import active_matches, router

# Creamos una app de prueba montando tu router
app = FastAPI()
app.include_router(router)


@pytest.fixture
def client():
    """Fixture que limpia el estado global antes y después de cada test."""
    active_matches.clear()
    with TestClient(app) as test_client:
        yield test_client
    active_matches.clear()


def test_websocket_rechaza_partido_inexistente(client: TestClient):
    """Verifica que el WS corte la conexión (Código 1008) si el partido no existe."""
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/matches/fantasma/ws/watch"):
            pass

    assert exc_info.value.code == 1008


def test_usuario_mirando_multiples_partidos_sin_crosstalk(client: TestClient):
    """CASO BORDE: Un usuario conectado a 2 partidos distintos no debe recibir datos cruzados."""

    # 1. Creamos dos partidos distintos
    client.post("/matches/partido-A/create", json={"duracion": 10, "players": {}, "scripts": {}})
    client.post("/matches/partido-B/create", json={"duracion": 10, "players": {}, "scripts": {}})

    # 2. Nos conectamos a ambos simultáneamente
    with client.websocket_connect("/matches/partido-A/ws/watch") as ws_A:
        with client.websocket_connect("/matches/partido-B/ws/watch") as ws_B:
            # Simulamos que el motor del Partido A reporta un gol
            ctrl_A = active_matches["partido-A"]["controller"]
            ctrl_A.on_goal("home", {"home": 1, "away": 0})

            # Simulamos que el motor del Partido B entra en entretiempo
            ctrl_B = active_matches["partido-B"]["controller"]
            ctrl_B.on_pause("ENTRETIEMPO")

            # 3. Verificamos que A recibió su gol y no la pausa
            msg_A = ws_A.receive_json()
            assert msg_A["event"] == "goal"
            assert msg_A["scoring_team"] == "home"

            # 4. Verificamos que B recibió su pausa y no el gol
            msg_B = ws_B.receive_json()
            assert msg_B["event"] == "match_pause"
            assert msg_B["reason"] == "ENTRETIEMPO"


def test_change_behavior_actualiza_script_inmediatamente(client: TestClient):
    """Verifica que cambiar el IA script impacta en el orquestador."""
    client.post(
        "/matches/test-match/create",
        json={"duracion": 10, "players": {}, "scripts": {"bot1": "pass"}},
    )

    with client.websocket_connect("/matches/test-match/ws/watch") as ws:
        # Enviamos el comando de cambio
        ws.send_json({"action": "change_behavior", "bot_id": "bot1", "new_script": "move(10, 10)"})

        # Validamos directamente en memoria
        orchestrator = active_matches["test-match"]["orchestrator"]
        assert orchestrator.bot_scripts["bot1"] == "move(10, 10)"


def test_substitute_player_respeta_pausa_y_limite(client: TestClient):
    """Verifica que los cambios se encolan, se aplican en pausa y hay límite de 3."""
    # Pre-cargamos un estado con jugadores
    client.post(
        "/matches/test-subs/create",
        json={"duracion": 10, "players": {}, "scripts": {"jugador_1": "pass"}},
    )

    orchestrator = active_matches["test-subs"]["orchestrator"]
    orchestrator.state["players"] = {
        "jugador_1": {"team": "home", "position": [100.0, 100.0], "cooldown": 0, "pacss": {}},
        "jugador_2": {"team": "home", "position": [150.0, 150.0], "cooldown": 0, "pacss": {}},
        "jugador_3": {"team": "home", "position": [200.0, 200.0], "cooldown": 0, "pacss": {}},
        "jugador_4": {"team": "home", "position": [250.0, 250.0], "cooldown": 0, "pacss": {}},
    }

    with client.websocket_connect("/matches/test-subs/ws/watch") as ws:
        controller = active_matches["test-subs"]["controller"]

        # --- CAMBIO 1 ---
        ws.send_json(
            {
                "action": "substitute_player",
                "team": "home",
                "out_id": "jugador_1",
                "in_id": "suplente_1",
                "in_data": {"pacss": {"speed": 99}, "script": "move(0,0)"},
            }
        )

        # El jugador 1 debe seguir en cancha porque no hubo pausa
        assert "jugador_1" in orchestrator.state["players"]
        assert "suplente_1" not in orchestrator.state["players"]

        # Disparamos la pausa
        controller.on_pause("PRIMER_COOLING_BREAK")

        # Ahora sí debió efectuarse
        assert "jugador_1" not in orchestrator.state["players"]
        assert "suplente_1" in orchestrator.state["players"]
        assert controller.subs_count["home"] == 1

        # --- CAMBIOS 2, 3 y 4 (Para probar el límite) ---
        cambios = [
            ("jugador_2", "suplente_2"),
            ("jugador_3", "suplente_3"),
            ("jugador_4", "suplente_4"),  # Este debería fallar
        ]

        for out_id, in_id in cambios:
            ws.send_json(
                {
                    "action": "substitute_player",
                    "team": "home",
                    "out_id": out_id,
                    "in_id": in_id,
                    "in_data": {"pacss": {}, "script": "pass"},
                }
            )
            controller.on_pause("PAUSA_MANUAL")
            ws.receive_json()

        # Verificamos que el límite de 3 frenó el último cambio
        assert controller.subs_count["home"] == 3
        assert "suplente_4" not in orchestrator.state["players"]
        assert "jugador_4" in orchestrator.state["players"]  # El 4to no salió
