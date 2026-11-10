from unittest.mock import patch

import pytest

from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.enums import MatchStatus


# --- Payload base de prueba para simular la respuesta del servicio ---
def get_mock_match_payload(match_id: str, score: int | None = None, has_lineup: bool = True):
    lineup_data = (
        {
            "formation": "4-4-2",
            "starters": [
                {
                    "id": "p1",
                    "name": "Jugador 1",
                    "number": 1,
                    "order": 1,
                    "behavior": {"id": "b1", "name": "Agresivo", "code": "move()"},
                    "pacss": {
                        "speed": 50,
                        "control": 50,
                        "power": 50,
                        "agility": 50,
                        "strength": 50,
                    },
                },
                {
                    "id": "p2",
                    "name": "Jugador 2",
                    "number": 2,
                    "order": 2,
                    "behavior": {"id": "b2", "name": "Defensivo", "code": "defend()"},
                    "pacss": {
                        "speed": 50,
                        "control": 50,
                        "power": 50,
                        "agility": 50,
                        "strength": 50,
                    },
                },
            ],
            "substitutes": [
                {
                    "id": "p3",
                    "name": "Suplente 1",
                    "number": 12,
                    "behavior": {"id": "b3", "name": "Pasivo", "code": "pass()"},
                    "pacss": {
                        "speed": 50,
                        "control": 50,
                        "power": 50,
                        "agility": 50,
                        "strength": 50,
                    },
                }
            ],
        }
        if has_lineup
        else None
    )

    return {
        "id": match_id,
        "league_id": "league-123",
        "status": MatchStatus.SCHEDULED if score is None else MatchStatus.IN_PROGRESS,
        "round": 1,
        "duration": 180,
        "match_time": 45.0 if score is not None else 0.0,
        "home": {
            "id": "club-home-1",
            "name": "Home Club",
            "avatar_url": "http://example.com/home.png",
            "primary_color": "#FFFFFF",
            "secondary_color": "#000000",
            "score": score,
            "lineup": lineup_data,
        },
        "away": {
            "id": "club-away-1",
            "name": "Away Club",
            "avatar_url": "http://example.com/away.png",
            "primary_color": "#FF0000",
            "secondary_color": "#0000FF",
            "score": score if score is None else (score - 1),
            "lineup": lineup_data,
        },
    }


# ---------------------------------------------------------------------------------
# Tests para GET /matches/{id}
# ---------------------------------------------------------------------------------


@pytest.mark.asyncio
@patch("futbot_server.api.routes.matches.get_match_service")
async def test_get_match_detail_success(mock_get_match, async_client, auth_headers):
    """
    Criterios:
    - Responde 200 con toda la información.
    - El campo score refleja el marcador (int).
    - Starters respeta el campo order.
    - Starters y substitutes incluyen el objeto behavior.
    """
    mock_payload = get_mock_match_payload("match-123", score=2, has_lineup=True)
    mock_get_match.return_value = mock_payload

    response = await async_client.get("/matches/match-123", headers=auth_headers)

    assert response.status_code == 200
    data = response.json()

    # Verificamos campos generales
    assert data["id"] == "match-123"
    assert data["status"] == MatchStatus.IN_PROGRESS.value

    # Verificamos score como int
    assert data["home"]["score"] == 2
    assert data["away"]["score"] == 1

    # Verificamos estructura del lineup y el objeto behavior
    home_lineup = data["home"]["lineup"]
    assert home_lineup is not None
    assert home_lineup["formation"] == "4-4-2"

    # Verificamos el 'order' en starters y que estén ordenados
    starters = home_lineup["starters"]
    assert len(starters) == 2
    assert "order" in starters[0]
    assert starters[0]["order"] == 1
    assert starters[1]["order"] == 2

    # Verificamos behavior simétrico
    assert "behavior" in starters[0]
    assert starters[0]["behavior"]["name"] == "Agresivo"

    substitutes = home_lineup["substitutes"]
    assert "order" not in substitutes[0]
    assert "behavior" in substitutes[0]


@pytest.mark.asyncio
@patch("futbot_server.api.routes.matches.get_match_service")
async def test_get_match_detail_null_lineup_and_score(mock_get_match, async_client, auth_headers):
    """
    Criterios:
    - Partido sin iniciar: el campo score es null.
    - Partido sin alinear: el campo lineup es null (no rompe la respuesta).
    """
    mock_payload = get_mock_match_payload("match-456", score=None, has_lineup=False)
    mock_get_match.return_value = mock_payload

    response = await async_client.get("/matches/match-456", headers=auth_headers)

    assert response.status_code == 200
    data = response.json()

    # Validamos que los nulos se serializan correctamente
    assert data["home"]["score"] is None
    assert data["away"]["score"] is None

    assert data["home"]["lineup"] is None
    assert data["away"]["lineup"] is None


@pytest.mark.asyncio
@patch("futbot_server.api.routes.matches.get_match_service")
async def test_get_match_detail_not_found(mock_get_match, async_client, auth_headers):
    """
    Criterio:
    - Dado un id inexistente, responde 404.
    """
    mock_get_match.side_effect = NotFoundError("Partido no encontrado")

    response = await async_client.get("/matches/match-inexistente", headers=auth_headers)

    assert response.status_code == 404
