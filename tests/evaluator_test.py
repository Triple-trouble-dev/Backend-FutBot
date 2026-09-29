import pytest

from futbot_server.services.sandbox.evaluator import run_script


@pytest.fixture
def match_state() -> dict:
    """Estado mínimo y válido para ejecutar un bot en las pruebas."""
    return {
        "ball": {"owner_id": "bot-1"},
        "players": {},
        "score": {"home": 0, "away": 0},
    }


def test_run_script_enqueues_actions_sequentially(match_state: dict) -> None:
    code = """
move(1, 2)
shoot(-1, 0.5, 7, True)
move(3, -4)
"""

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == [
        {"type": "move", "dx": 1.0, "dy": 2.0},
        {"type": "shoot", "dx": -1.0, "dy": 0.5, "power": 7, "auto": True},
        {"type": "move", "dx": 3.0, "dy": -4.0},
    ]


def test_run_script_rejects_while_loop(match_state: dict) -> None:
    code = """
while True:
    move(1, 0)
"""

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == []


def test_run_script_rejects_for_loop(match_state: dict) -> None:
    code = """
for _ in range(3):
    move(1, 0)
"""

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == []


def test_run_script_rejects_async_for_loop(match_state: dict) -> None:
    code = """
async def tick():
    async for _ in []:
        move(1, 0)
"""

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == []


def test_run_script_rejects_import_os(match_state: dict) -> None:
    code = "import os\nmove(1, 0)"

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == []


def test_run_script_rejects_eval(match_state: dict) -> None:
    code = "eval('move(1, 0)')"

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == []


def test_run_script_rejects_exec(match_state: dict) -> None:
    code = "exec('move(1, 0)')"

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == []


def test_run_script_rejects_os_function_access(match_state: dict) -> None:
    code = "__import__('os').getcwd()"

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == []


def test_run_script_returns_empty_list_for_undefined_variable(match_state: dict) -> None:
    code = "move(undefined_variable, 0)"

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == []


def test_run_script_returns_empty_list_for_division_by_zero(match_state: dict) -> None:
    code = "move(1 / 0, 0)"

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == []


def test_run_script_returns_empty_list_for_syntax_error(match_state: dict) -> None:
    code = "move(1, 0"

    actions = run_script(code, bot_id="bot-1", match_state=match_state)

    assert actions == []
