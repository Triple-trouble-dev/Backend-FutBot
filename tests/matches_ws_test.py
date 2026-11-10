import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.websockets import WebSocketDisconnect

from futbot_server.api.routes.matches import router
from futbot_server.core.dependecies import get_current_user, get_db_session
from futbot_server.core.exceptions import UnauthorizedError
from futbot_server.services.match import active_matches

app = FastAPI()
app.include_router(router)


def get_base_payload() -> dict:
    """Retorna un payload base válido para pasar las validaciones de Pydantic y la BD."""
    return {
        "league_id": None,
        "type": "friendly",
        "round": None,
        "duration": 10,
        "home_club_id": "00000000-0000-0000-0000-000000000001",
        "away_club_id": "00000000-0000-0000-0000-000000000002",
        "home_lineup_id": "00000000-0000-0000-0000-000000000011",
        "away_lineup_id": "00000000-0000-0000-0000-000000000022",
        "players": {},
        "scripts": {},
    }


def override_get_current_user():
    mock_user = MagicMock()
    mock_user.id = uuid.uuid4()
    return mock_user


def override_get_db():
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []  # Simula que no hay DTBehaviors
    mock_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = mock_result

    async def mock_refresh(instance):
        if not getattr(instance, "id", None):
            instance.id = str(uuid.uuid4())

    mock_db.refresh = AsyncMock(side_effect=mock_refresh)

    async def mock_get(model, obj_id, **kwargs):
        if model.__name__ == "Match":
            match_mock = MagicMock()
            match_mock.id = obj_id
            match_mock.home_club_id = "00000000-0000-0000-0000-000000000001"
            match_mock.away_club_id = "00000000-0000-0000-0000-000000000002"

            def create_player(pid):
                lp = MagicMock()
                lp.player.id = pid
                return lp

            match_mock.home_lineup.lineup_players = [
                create_player("bot1"),
                create_player("jugador_1"),
                create_player("jugador_2"),
                create_player("jugador_3"),
                create_player("jugador_4"),
                create_player("suplente_1"),
                create_player("suplente_2"),
                create_player("suplente_3"),
                create_player("suplente_4"),
            ]
            match_mock.away_lineup.lineup_players = []
            return match_mock

        elif model.__name__ == "Behavior":
            behavior_mock = MagicMock()
            if obj_id == "script_ajeno":
                behavior_mock.club_id = "00000000-0000-0000-0000-000000000999"
            else:
                behavior_mock.club_id = "00000000-0000-0000-0000-000000000001"
            return behavior_mock

        return None

    mock_db.get = AsyncMock(side_effect=mock_get)
    yield mock_db


@pytest.fixture
def client():
    active_matches.clear()
    app.dependency_overrides.clear()
    app.dependency_overrides[get_db_session] = override_get_db

    # Mantenemos el override para endpoints HTTP clásicos
    app.dependency_overrides[get_current_user] = override_get_current_user

    mock_user = override_get_current_user()

    # Parcheamos get_current_user específicamente donde se importa en matches.py
    # para interceptar la validación manual del WebSocket
    with patch(
        "futbot_server.api.routes.matches.get_current_user", new_callable=AsyncMock
    ) as mock_gcu:

        async def mock_auth(token, db):
            if token == "invalid_token":
                raise UnauthorizedError("Token inválido")
            return mock_user

        mock_gcu.side_effect = mock_auth

        with patch(
            "futbot_server.services.match.get_club_from_user", new_callable=AsyncMock
        ) as mock_get_club:
            mock_club = MagicMock()
            mock_club.id = "00000000-0000-0000-0000-000000000001"
            mock_get_club.return_value = mock_club

            with TestClient(app) as test_client:
                yield test_client

    app.dependency_overrides.clear()
    active_matches.clear()


def test_websocket_rechaza_sin_autenticacion(client: TestClient):
    res = client.post("/matches/create", json=get_base_payload())
    match_id = res.json()["id"]

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(f"/matches/{match_id}/ws/watch") as ws:
            # Mandamos un comando cualquiera sin habernos autenticado
            ws.send_json({"action": "change_behavior", "bot_id": "bot1"})
            ws.receive_json()

    assert exc_info.value.code == 1008


def test_websocket_rechaza_token_invalido(client: TestClient):
    res = client.post("/matches/create", json=get_base_payload())
    match_id = res.json()["id"]

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(f"/matches/{match_id}/ws/watch") as ws:
            # Enviamos la acción correcta pero con un token que nuestro mock rechaza
            ws.send_json({"action": "authenticate", "token": "invalid_token"})
            ws.receive_json()

    assert exc_info.value.code == 1008


def test_websocket_rechaza_partido_inexistente(client: TestClient):
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/matches/fantasma/ws/watch") as ws:
            ws.send_json({"action": "authenticate", "token": "valid_token"})
            ws.receive_json()

    assert exc_info.value.code == 1008


def test_usuario_mirando_multiples_partidos_sin_crosstalk(client: TestClient):
    res_a = client.post("/matches/create", json=get_base_payload())
    id_a = res_a.json()["id"]

    res_b = client.post("/matches/create", json=get_base_payload())
    id_b = res_b.json()["id"]

    with client.websocket_connect(f"/matches/{id_a}/ws/watch") as ws_A:
        ws_A.send_json({"action": "authenticate", "token": "valid_token"})
        ws_A.receive_json()

        with client.websocket_connect(f"/matches/{id_b}/ws/watch") as ws_B:
            ws_B.send_json({"action": "authenticate", "token": "valid_token"})
            ws_B.receive_json()

            ctrl_A = active_matches[id_a]["controller"]
            ctrl_A.on_goal("home", {"home": 1, "away": 0})

            ctrl_B = active_matches[id_b]["controller"]
            ctrl_B.on_pause("ENTRETIEMPO", True)

            msg_A = ws_A.receive_json()
            assert msg_A["event"] == "goal"
            assert msg_A["scoring_team"] == "home"

            msg_B = ws_B.receive_json()
            assert msg_B["event"] == "match_pause"
            assert msg_B["reason"] == "ENTRETIEMPO"


def test_change_behavior_actualiza_script_inmediatamente(client: TestClient):
    payload = get_base_payload()
    payload["scripts"] = {"bot1": "pass"}

    res = client.post("/matches/create", json=payload)
    match_id = res.json()["id"]

    with client.websocket_connect(f"/matches/{match_id}/ws/watch") as ws:
        ws.send_json({"action": "authenticate", "token": "valid_token"})
        ws.receive_json()
        ws.send_json({"action": "change_behavior", "bot_id": "bot1", "new_script": "move(10, 10)"})

        time.sleep(0.05)

        orchestrator = active_matches[match_id]["orchestrator"]
        assert orchestrator.bot_scripts["bot1"] == "move(10, 10)"


def test_substitute_player_respeta_pausa_y_limite(client: TestClient):
    payload = get_base_payload()
    payload["scripts"] = {"jugador_1": "pass"}

    res = client.post("/matches/create", json=payload)
    match_id = res.json()["id"]

    orchestrator = active_matches[match_id]["orchestrator"]
    orchestrator.state["players"] = {
        "jugador_1": {"team": "home", "position": [100.0, 100.0], "cooldown": 0, "pacss": {}},
        "jugador_2": {"team": "home", "position": [150.0, 150.0], "cooldown": 0, "pacss": {}},
        "jugador_3": {"team": "home", "position": [200.0, 200.0], "cooldown": 0, "pacss": {}},
        "jugador_4": {"team": "home", "position": [250.0, 250.0], "cooldown": 0, "pacss": {}},
    }

    with client.websocket_connect(f"/matches/{match_id}/ws/watch") as ws:
        ws.send_json({"action": "authenticate", "token": "valid_token"})
        ws.receive_json()
        controller = active_matches[match_id]["controller"]

        ws.send_json(
            {
                "action": "substitute_player",
                "team": "home",
                "out_id": "jugador_1",
                "in_id": "suplente_1",
                "in_data": {"pacss": {"speed": 99}, "script": "move(0,0)"},
            }
        )

        time.sleep(0.05)

        assert "jugador_1" in orchestrator.state["players"]
        assert "suplente_1" not in orchestrator.state["players"]

        controller.on_pause("PRIMER_COOLING_BREAK", False)
        ws.receive_json()

        assert "jugador_1" not in orchestrator.state["players"]
        assert "suplente_1" in orchestrator.state["players"]
        assert controller.subs_count["home"] == 1

        cambios = [
            ("jugador_2", "suplente_2"),
            ("jugador_3", "suplente_3"),
            ("jugador_4", "suplente_4"),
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
            time.sleep(0.05)
            controller.on_pause("PAUSA_MANUAL", False)
            ws.receive_json()

        assert controller.subs_count["home"] == 3
        assert "suplente_4" not in orchestrator.state["players"]
        assert "jugador_4" in orchestrator.state["players"]


def test_change_behavior_rechaza_jugador_ajeno(client: TestClient):
    payload = get_base_payload()
    res = client.post("/matches/create", json=payload)
    match_id = res.json()["id"]

    with client.websocket_connect(f"/matches/{match_id}/ws/watch") as ws:
        ws.send_json({"action": "authenticate", "token": "valid_token"})
        ws.receive_json()

        ws.send_json(
            {
                "action": "change_behavior",
                "bot_id": "jugador_rival",
                "script_id": "script_valido",
                "new_script": "move(10, 10)",
            }
        )

        response = ws.receive_json()
        assert "error" in response
        assert response["error"] == "El jugador no pertenece a tu equipo o alineación."


def test_change_behavior_rechaza_script_ajeno(client: TestClient):
    payload = get_base_payload()
    res = client.post("/matches/create", json=payload)
    match_id = res.json()["id"]

    with client.websocket_connect(f"/matches/{match_id}/ws/watch") as ws:
        ws.send_json({"action": "authenticate", "token": "valid_token"})
        ws.receive_json()

        ws.send_json(
            {
                "action": "change_behavior",
                "bot_id": "bot1",
                "script_id": "script_ajeno",
                "new_script": "move(10, 10)",
            }
        )

        response = ws.receive_json()
        assert "error" in response
        assert response["error"] == "El script proporcionado no pertenece a tu club."


def test_substitute_player_rechaza_jugador_ajeno(client: TestClient):
    payload = get_base_payload()
    res = client.post("/matches/create", json=payload)
    match_id = res.json()["id"]

    with client.websocket_connect(f"/matches/{match_id}/ws/watch") as ws:
        ws.send_json({"action": "authenticate", "token": "valid_token"})
        ws.receive_json()

        ws.send_json(
            {
                "action": "substitute_player",
                "team": "home",
                "out_id": "jugador_1",
                "in_id": "jugador_rival",
                "in_data": {"pacss": {}, "script": "pass"},
            }
        )

        response = ws.receive_json()
        assert "error" in response
        assert response["error"] == "Los jugadores indicados para la sustitución no son válidos."
