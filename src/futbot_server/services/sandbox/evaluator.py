import ast
from typing import Any

from restricted.core import Restrictor

from futbot_server.services.sandbox.context import BotContext, DTContext


class CheckNoLoop(ast.NodeVisitor):
    def visit_For(self, node: ast.For) -> None:
        raise SyntaxError(
            "No se permiten bucles dentro del código. El script se evalúa una vez por tick."
        )

    def visit_While(self, node: ast.While) -> None:
        raise SyntaxError(
            "No se permiten bucles dentro del código. El script se evalúa una vez por tick."
        )

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        raise SyntaxError(
            "No se permiten bucles dentro del código. El script se evalúa una vez por tick."
        )


def run_script(code: str, bot_id: str, match_state: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(code)
        CheckNoLoop().visit(tree)
    except (SyntaxError, ValueError) as e:
        print(f"[Sandbox] Bucle detectado o error de sintaxis en bot {bot_id}: {e}")
        return []

    restrictor = Restrictor(
        whitelist=[
            "min",
            "max",
            "len",
            "abs",
            "round",
            "int",
            "float",
            "bool",
            "list",
            "dict",
            "set",
            "tuple",
        ]
    )

    try:
        validated_code = restrictor.restrict(code)
        compiled_code = compile(validated_code, "<bot_script>", "exec")
    except Exception as e:
        print(f"[Sandbox] Código no permitido en bot {bot_id}: {e}")
        return []

    context = BotContext(bot_id, match_state)

    safe_globals = {
        "__builtins__": {},
        # --- Primitivas Inyectadas ---
        "move": context.move,
        "shoot": context.shoot,
        "position": context.position,
        "get_own_id": context.get_own_id,
        "has_ball": context.has_ball,
        "get_players_ids": context.get_players_ids,
        "on_team": context.on_team,
        "get_ball_position": context.get_ball_position,
        "get_goal_position": context.get_goal_position,
        "get_match_time": context.get_match_time,
        "get_attributes": context.get_attributes,
        "get_score": context.get_score,
        # --- Funciones seguras ---
        "abs": abs,
        "min": min,
        "max": max,
        "len": len,
        "round": round,
        "int": int,
        "float": float,
        "bool": bool,
        "list": list,
        "dict": dict,
        "set": set,
        "tuple": tuple,
        "True": True,
        "False": False,
        "None": None,
    }

    try:
        exec(compiled_code, safe_globals, {})
    except Exception as e:
        print(f"[Sandbox] Error lógico en bot {bot_id}: {e}")

    return context.actions


def run_dt_script(
    code: str, team: str, match_state: dict[str, Any]
) -> dict[str, list[dict[str, Any]]]:
    try:
        tree = ast.parse(code)
        CheckNoLoop().visit(tree)
    except (SyntaxError, ValueError) as e:
        print(f"[Sandbox] Bucle detectado o error de sintaxis en DT {team}: {e}")
        return {"substitutions": [], "behavior_changes": []}

    restrictor = Restrictor(
        whitelist=[
            "min",
            "max",
            "len",
            "abs",
            "round",
            "int",
            "float",
            "bool",
            "list",
            "dict",
            "set",
            "tuple",
        ]
    )

    try:
        validated_code = restrictor.restrict(code)
        compiled_code = compile(validated_code, "<dt_script>", "exec")
    except Exception as e:
        print(f"[Sandbox] Código no permitido en DT {team}: {e}")
        return {"substitutions": [], "behavior_changes": []}

    context = DTContext(team, match_state)

    safe_globals = {
        "__builtins__": {},
        # --- Primitivas Inyectadas del DT ---
        "substitute_player": context.substitute_player,
        "change_behavior": context.change_behavior,
        "get_team": context.get_team,
        "get_players_ids": context.get_players_ids,
        "get_match_time": context.get_match_time,
        "get_substitutes_ids": context.get_substitutes_ids,
        "get_score": context.get_score,
        "get_ball_position": context.get_ball_position,
        "get_attributes": context.get_attributes,
        # --- Funciones seguras ---
        "abs": abs,
        "min": min,
        "max": max,
        "len": len,
        "round": round,
        "int": int,
        "float": float,
        "bool": bool,
        "list": list,
        "dict": dict,
        "set": set,
        "tuple": tuple,
        "True": True,
        "False": False,
        "None": None,
    }

    try:
        exec(compiled_code, safe_globals, {})
    except Exception as e:
        print(f"[Sandbox] Error lógico en DT {team}: {e}")

    # Devolvemos un diccionario con ambas colas de acciones por separado
    return {"substitutions": context.substitutions, "behavior_changes": context.behavior_changes}
