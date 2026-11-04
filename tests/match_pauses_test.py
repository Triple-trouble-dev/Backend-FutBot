import time
from unittest.mock import AsyncMock, patch

import pytest

from futbot_server.services.sandbox.livematch import MatchController
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator

TICKS_PER_SECOND = 30
MATCH_DURATION_SECONDS = 4
PAUSE_DURATION_SECONDS = 0.3
SLEEP_GRANULARITY_SECONDS = 0.2  # the pause loop sleeps 0.1s between checks


# -------------------------------------------------------------------------------------
def build_match_state():
    return {
        "match_time": 0.0,
        "score": {"home": 0, "away": 0},
        "ball": {"position": [400.0, 300.0], "velocity": [0.0, 0.0]},
        "players": {
            "7": {"team": "home", "position": [100.0, 300.0], "cooldown": 0, "pacss": {}},
        },
    }


# -------------------------------------------------------------------------------------
def build_pause_recording():
    return {
        "events": [],
        "started_reasons": [],
        "start_times": {},
        "end_times": {},
        "ticks_at_start": {},
        "ticks_at_end": {},
    }


# -------------------------------------------------------------------------------------
def record_pause_events(orchestrator, recorded_pauses):
    def on_pause_event(reason, is_pause_start):
        current_time = time.perf_counter()
        recorded_pauses["events"].append((reason, is_pause_start))

        if is_pause_start:
            recorded_pauses["started_reasons"].append(reason)
            recorded_pauses["start_times"][reason] = current_time
            recorded_pauses["ticks_at_start"][reason] = orchestrator.tick_actual
        else:
            recorded_pauses["end_times"][reason] = current_time
            recorded_pauses["ticks_at_end"][reason] = orchestrator.tick_actual

    orchestrator.en_pausa.append(on_pause_event)


# -------------------------------------------------------------------------------------
# Cuando un test declara un parámetro con el mismo nombre que una fixture,
# pytest ejecuta la fixture antes del test y le pasa el resultado. no son tests,
# son piezas que los tests piden por nombre como parámetro.
@pytest.fixture
def recorded_pauses(orchestrator):
    pause_recording = build_pause_recording()
    record_pause_events(orchestrator, pause_recording)
    return pause_recording


# -------------------------------------------------------------------------------------
@pytest.fixture
def orchestrator():
    with patch("futbot_server.services.sandbox.orchestrator.Engine"):
        yield MatchOrchestrator(
            build_match_state(),
            {},
            tps=TICKS_PER_SECOND,
            duracion=MATCH_DURATION_SECONDS,
            duracion_pausas=PAUSE_DURATION_SECONDS,
        )


# -------------------------------------------------------------------------------------
@pytest.fixture
def controller(orchestrator):
    match_controller = MatchController(orchestrator)
    match_controller.ws_manager.broadcast = AsyncMock()
    return match_controller


# -------------------------------------------------------------------------------------
def test_pauses_are_scheduled_at_distinct_ticks_with_reason(orchestrator):
    assert orchestrator.pausas == {
        30: "PRIMER_COOLING_BREAK",
        60: "ENTRETIEMPO",
        90: "SEGUNDO_COOLING_BREAK",
    }


# -------------------------------------------------------------------------------------
def test_check_pauses_starts_pause_and_notifies(orchestrator, recorded_pauses):
    orchestrator.tick_actual = 60
    orchestrator._check_pausas()

    assert orchestrator.pausado is True
    assert orchestrator.pausa_actual == "ENTRETIEMPO"
    assert recorded_pauses["events"] == [("ENTRETIEMPO", True)]


# -------------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_automatic_pauses_have_same_length_and_do_not_count_as_match_time(
    orchestrator, recorded_pauses
):
    await orchestrator.run()

    assert len(recorded_pauses["start_times"]) == 3
    assert len(recorded_pauses["end_times"]) == 3

    for reason in recorded_pauses["start_times"]:
        pause_length = recorded_pauses["end_times"][reason] - recorded_pauses["start_times"][reason]
        assert pause_length >= PAUSE_DURATION_SECONDS
        assert pause_length == pytest.approx(PAUSE_DURATION_SECONDS, abs=SLEEP_GRANULARITY_SECONDS)

        assert recorded_pauses["ticks_at_end"][reason] == recorded_pauses["ticks_at_start"][reason]

    assert orchestrator.state["match_time"] == pytest.approx(MATCH_DURATION_SECONDS)
    assert orchestrator.terminado is True


# -------------------------------------------------------------------------------------
def test_pause_end_includes_substitutions(orchestrator, controller):
    controller.handle_substitute_player("home", "7", "12", {"pacss": {}, "script": "pass"})

    controller.on_pause("ENTRETIEMPO", False)

    payload = controller.ws_manager.broadcast.call_args[0][0]
    assert payload["event"] == "match_pause_ended"
    assert payload["reason"] == "ENTRETIEMPO"
    assert payload["news_lineups"] == [
        {
            "team": "home",
            "out_id": "7",
            "in_id": "12",
            "position": [100.0, 300.0],
            "subs_remaining": 2,
        }
    ]
    assert "12" in orchestrator.state["players"]
    assert "7" not in orchestrator.state["players"]


# -------------------------------------------------------------------------------------
def test_pause_end_without_changes_sends_empty_list(controller):
    controller.on_pause("PRIMER_COOLING_BREAK", False)

    payload = controller.ws_manager.broadcast.call_args[0][0]
    assert payload["event"] == "match_pause_ended"
    assert payload["news_lineups"] == []


# -------------------------------------------------------------------------------------
def test_finalizar_pausa_resets_ball_to_center(orchestrator):
    orchestrator.pausado = True
    orchestrator.pausa_actual = "ENTRETIEMPO"

    orchestrator.state["ball"]["position"] = [120.0, 45.0]
    orchestrator.state["ball"]["velocity"] = [3.0, -2.0]

    orchestrator._finalizar_pausa()

    assert orchestrator.state["ball"]["position"] == [500.0, 300.0]
    assert orchestrator.state["ball"]["velocity"] == [0.0, 0.0]


# -------------------------------------------------------------------------------------
def test_finalizar_pausa_resets_player_to_initial_position(orchestrator):
    orchestrator.pausado = True
    orchestrator.pausa_actual = "ENTRETIEMPO"

    orchestrator.state["players"]["7"]["position"] = [999.0, 1.0]

    orchestrator._finalizar_pausa()

    assert orchestrator.state["players"]["7"]["position"] == [100.0, 300.0]


# -------------------------------------------------------------------------------------
def test_finalizar_pausa_resets_cooldowns(orchestrator):
    orchestrator.pausado = True
    orchestrator.pausa_actual = "ENTRETIEMPO"

    orchestrator.state["players"]["7"]["cooldown"] = 12

    orchestrator._finalizar_pausa()

    assert orchestrator.state["players"]["7"]["cooldown"] == 0


# -------------------------------------------------------------------------------------
def test_finalizar_pausa_resets_position_using_copy_not_reference(orchestrator):
    # el test verifica si pisar la posicion actual
    # del jugador afecta la posicion inicial (no deberia)
    orchestrator.pausado = True
    orchestrator.pausa_actual = "ENTRETIEMPO"
    orchestrator.state["players"]["7"]["position"] = [999.0, 1.0]

    orchestrator._finalizar_pausa()
    orchestrator.state["players"]["7"]["position"][0] = 777.0

    assert orchestrator.pos_iniciales["7"] == [100.0, 300.0]


# -------------------------------------------------------------------------------------
def test_finalizar_pausa_does_nothing_if_no_pausa_actual(orchestrator):
    orchestrator.pausado = False
    orchestrator.pausa_actual = None

    original_ball_position = list(orchestrator.state["ball"]["position"])
    original_player_position = list(orchestrator.state["players"]["7"]["position"])

    orchestrator._finalizar_pausa()

    assert orchestrator.state["ball"]["position"] == original_ball_position
    assert orchestrator.state["players"]["7"]["position"] == original_player_position
