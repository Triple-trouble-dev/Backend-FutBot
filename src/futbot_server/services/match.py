import asyncio
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_club_from_user, get_match_dt_behaviors
from futbot_server.core.exceptions import NotFoundError
from futbot_server.models.behavior import Behavior
from futbot_server.models.club import Lineup, LineupPlayer
from futbot_server.models.competition import (
    ClubStatistics,
    League,
    LeagueMembership,
    Match,
)
from futbot_server.models.enums import (
    LineupRole,
    MatchStatus,
    MatchType,
    WatcherStatus,
)
from futbot_server.models.player import Player
from futbot_server.models.user import User
from futbot_server.schemas.match import MatchCreatePayload, MatchGetPayload, PointsFromMatch
from futbot_server.services.inbox import mark_match_as_finished_service
from futbot_server.services.sandbox.livematch import MatchController
from futbot_server.services.sandbox.orchestrator import MatchOrchestrator

active_matches: dict[str, dict[str, Any]] = {}

# Puntos que se dan a cada club al ganar, perder o empatar
POINTS_WIN = 3
POINTS_DRAW = 1
POINTS_LOSS = 0


# --------------------------------------------------------------------------
def map_lineup(lineup: Lineup | None) -> dict[str, Any] | None:
    if not lineup:
        return None

    return {
        "formation": lineup.positions,
        "starters": [
            {
                "id": str(lp.player.id),
                "name": lp.player.name,
                "number": lp.player.number,
                "order": lp.order,
                "behavior": {
                    "id": str(lp.player.behavior.id),
                    "name": lp.player.behavior.name,
                    "code": lp.player.behavior.code,
                }
                if lp.player.behavior
                else None,
                "pacss": {
                    "speed": lp.player.speed,
                    "control": lp.player.control,
                    "power": lp.player.power,
                    "agility": lp.player.agility,
                    "strength": lp.player.strength,
                },
            }
            for lp in lineup.lineup_players
            if lp.role == LineupRole.STARTER
        ],
        "substitutes": [
            {
                "id": str(lp.player.id),
                "name": lp.player.name,
                "number": lp.player.number,
                "behavior": {
                    "id": str(lp.player.behavior.id),
                    "name": lp.player.behavior.name,
                    "code": lp.player.behavior.code,
                }
                if lp.player.behavior
                else None,
                "pacss": {
                    "speed": lp.player.speed,
                    "control": lp.player.control,
                    "power": lp.player.power,
                    "agility": lp.player.agility,
                    "strength": lp.player.strength,
                },
            }
            for lp in lineup.lineup_players
            if lp.role == LineupRole.SUBSTITUTE
        ],
    }


# --------------------------------------------------------------------------
# Tarea de fondo que corre el partido
async def run_match_task(
    match_id: str, db: DbSessionDep, orchestrator: MatchOrchestrator, controller: MatchController
) -> None:
    await orchestrator.run()

    # Cuando el while loop de run() termina, enviamos el evento final
    await controller.ws_manager.broadcast({"event": "match_end"})

    final_match = await db.scalar(select(Match).where(Match.id == match_id))
    if final_match:
        final_match.status = MatchStatus.FINISHED
        final_match.home_score = orchestrator.state["score"]["home"]
        final_match.away_score = orchestrator.state["score"]["away"]
        final_match.match_time = orchestrator.state["match_time"]

        if orchestrator.penales:
            final_match.home_penalty_score = orchestrator.state["penalties_score"]["home"]
            final_match.away_penalty_score = orchestrator.state["penalties_score"]["away"]

        # Actualizo LeagueMembership
        await update_league_membership(db, final_match)

        # Actualizo stats
        await update_club_statistics(db, final_match)

        await db.commit()
        await mark_match_as_finished_service(db, match_id)

    del active_matches[match_id]


# --------------------------------------------------------------------------
async def create_match_service(db: AsyncSession, payload: MatchCreatePayload) -> str:
    new_match = Match(
        league_id=payload.league_id,
        type=payload.type,
        status="scheduled",
        round=payload.round,
        duration=payload.duration,
        match_time=0.0,
        home_club_id=payload.home_club_id,
        away_club_id=payload.away_club_id,
        home_lineup_id=payload.home_lineup_id,
        away_lineup_id=payload.away_lineup_id,
        home_score=0,
        away_score=0,
    )

    db.add(new_match)
    await db.commit()
    await db.refresh(new_match)

    dt_codes = await get_match_dt_behaviors(db, payload.home_club_id, payload.away_club_id)

    home_lineup = await db.get(
        Lineup,
        payload.home_lineup_id,
        options=[
            selectinload(Lineup.lineup_players)
            .selectinload(LineupPlayer.player)
            .selectinload(Player.behavior)
        ],
        populate_existing=True,
    )

    away_lineup = await db.get(
        Lineup,
        payload.away_lineup_id,
        options=[
            selectinload(Lineup.lineup_players)
            .selectinload(LineupPlayer.player)
            .selectinload(Player.behavior)
        ],
        populate_existing=True,
    )

    substitutes: dict[str, dict[str, Any]] = {}

    for lineup, team in [(home_lineup, "home"), (away_lineup, "away")]:
        if lineup:
            for lp in lineup.lineup_players:
                if lp.role == LineupRole.SUBSTITUTE:
                    pid = str(lp.player_id)
                    substitutes[pid] = {
                        "team": team,
                        "cooldown": 0,
                        "pacss": {
                            "power": lp.player.power,
                            "agility": lp.player.agility,
                            "control": lp.player.control,
                            "speed": lp.player.speed,
                            "strength": lp.player.strength,
                        },
                        "behaviour_id": lp.player.behavior.id if lp.player.behavior else None,
                        "script": lp.player.behavior.code if lp.player.behavior else "move(0, 0)",
                    }
    # -------------------------------------------------------------------

    match_id_str = str(new_match.id)

    state: dict[str, Any] = {
        "match_time": 0.0,
        "score": {"home": 0, "away": 0},
        "ball": {"position": [500.0, 300.0], "velocity": [0.0, 0.0]},
        "goals": {"home": [0.0, 300.0], "away": [1000.0, 300.0]},
        "players": payload.players,
        "substitutes": substitutes,
        "club_ids": {
            "home": str(payload.home_club_id),
            "away": str(payload.away_club_id),
        },
    }

    orchestrator = MatchOrchestrator(
        state, payload.scripts, tps=30, duracion=payload.duration, dt_scripts=dt_codes
    )
    controller = MatchController(orchestrator)

    active_matches[match_id_str] = {"orchestrator": orchestrator, "controller": controller}

    return match_id_str


async def match_stream_service(
    websocket: WebSocket, match_id: str, db: AsyncSession, current_user: User
) -> None:
    if match_id not in active_matches:
        await websocket.close(code=1008, reason="Match not found")
        return

    # Recuperamos el controller específico de este partido
    controller = active_matches[match_id]["controller"]
    await controller.connect_client(websocket)

    club = await get_club_from_user(db, current_user)

    match = await db.get(
        Match,
        match_id,
        options=[
            selectinload(Match.home_lineup)
            .selectinload(Lineup.lineup_players)
            .selectinload(LineupPlayer.player),
            selectinload(Match.away_lineup)
            .selectinload(Lineup.lineup_players)
            .selectinload(LineupPlayer.player),
        ],
    )

    if not match:
        await websocket.close(code=1008, reason="Match not found in database")
        return

    watcher = WatcherStatus.EXTERNAL
    team = "none"
    valid_bot_ids = set()

    match club.id:
        case match.home_club_id:
            watcher = WatcherStatus.HOME
            team = "home"
            if match.home_lineup:
                valid_bot_ids = {str(lp.player.id) for lp in match.home_lineup.lineup_players}
        case match.away_club_id:
            watcher = WatcherStatus.VISITOR
            team = "away"
            if match.away_lineup:
                valid_bot_ids = {str(lp.player.id) for lp in match.away_lineup.lineup_players}
        case _:
            watcher = WatcherStatus.EXTERNAL

    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action")

            # Pasamos los comandos al controller correspondiente
            if action == "change_behavior" and watcher is not WatcherStatus.EXTERNAL:
                bot_id = data.get("bot_id")
                new_script_id = data.get("script_id")

                # Validar que el bot_id corresponda a la alineación del usuario
                if bot_id not in valid_bot_ids:
                    await websocket.send_json(
                        {"error": "El jugador no pertenece a tu equipo o alineación."}
                    )
                    continue

                # Validar que el nuevo behavior le pertenezca al club
                if new_script_id:
                    behavior = await db.get(Behavior, new_script_id)
                    if not behavior or behavior.club_id != club.id:
                        await websocket.send_json(
                            {"error": "El script proporcionado no pertenece a tu club."}
                        )
                        continue

                controller.handle_change_behavior(
                    bot_id=bot_id, new_script=data.get("new_script"), script_id=new_script_id
                )

            elif action == "substitute_player" and watcher is not WatcherStatus.EXTERNAL:
                out_id = data.get("out_id")
                in_id = data.get("in_id")

                # Validar que ambos jugadores (el que entra y el que sale) sean parte
                # de la alineación autorizada
                if out_id not in valid_bot_ids or in_id not in valid_bot_ids:
                    await websocket.send_json(
                        {"error": "Los jugadores indicados para la sustitución no son válidos."}
                    )
                    continue

                controller.handle_substitute_player(data["team"], out_id, in_id, data["in_data"])

            elif action == "toggle_dt" and watcher is not WatcherStatus.EXTERNAL:
                active = data.get("active")
                controller.handle_toggle_dt(team, active)

    except WebSocketDisconnect:
        controller.ws_manager.disconnect(websocket)


async def match_start_service(match_id: str, db: DbSessionDep) -> dict[str, str]:
    if match_id not in active_matches:
        raise NotFoundError(message="Match not found")

    orchestrator = active_matches[match_id]["orchestrator"]
    controller = active_matches[match_id]["controller"]

    db_match = await db.scalar(select(Match).where(Match.id == match_id))
    if not db_match:
        raise NotFoundError(message="Match not found in database")

    db_match.status = MatchStatus.IN_PROGRESS
    db_match.home_score = 0
    db_match.away_score = 0
    await db.commit()

    asyncio.create_task(run_match_task(match_id, db, orchestrator, controller))
    return {"status": "Match started"}


async def get_match_service(db: AsyncSession, match_id: str) -> MatchGetPayload:
    #    (Club -> Lineup -> LineupPlayer -> Player -> Behavior)
    match = await db.get(
        Match,
        match_id,
        options=[
            selectinload(Match.home_club),
            selectinload(Match.away_club),
            # Carga completa para el local
            selectinload(Match.home_lineup)
            .selectinload(Lineup.lineup_players)
            .selectinload(LineupPlayer.player)
            .selectinload(Player.behavior),
            # Carga completa para el visitante
            selectinload(Match.away_lineup)
            .selectinload(Lineup.lineup_players)
            .selectinload(LineupPlayer.player)
            .selectinload(Player.behavior),
        ],
    )

    if match is None:
        raise NotFoundError("Partido no encontrado")

    return MatchGetPayload(
        id=str(match.id),
        league_id=str(match.league_id) if match.league_id else None,
        status=match.status,
        round=match.round or 0,
        duration=match.duration,
        match_time=match.match_time,
        home={
            "id": str(match.home_club_id),
            "name": match.home_club.name,
            "avatar_url": match.home_club.avatar_url,
            "primary_color": match.home_club.primary_color,
            "secondary_color": match.home_club.secondary_color,
            "score": match.home_score,
            "lineup": map_lineup(match.home_lineup),
        },
        away={
            "id": str(match.away_club_id),
            "name": match.away_club.name,
            "avatar_url": match.away_club.avatar_url,
            "primary_color": match.away_club.primary_color,
            "secondary_color": match.away_club.secondary_color,
            "score": match.away_score,
            "lineup": map_lineup(match.away_lineup),
        },
    )


# ------ Auxiliares para calcular puntos al finalizar el partido -----------------


# Funcion pura para calcular los puntos de cada partido individual
def _calculate_match_points(
    goals_for: int | None,
    goals_against: int | None,
    penalties_for: int | None = None,
    penalties_against: int | None = None,
) -> PointsFromMatch:

    points_from_match: PointsFromMatch = PointsFromMatch()

    goals_for = goals_for or 0
    goals_against = goals_against or 0

    # wins, losses and draws:
    if goals_for > goals_against:
        points_from_match.wins = 1
    elif goals_for < goals_against:
        points_from_match.losses = 1

    elif penalties_for is not None and penalties_against is not None:
        points_from_match.wins = int(penalties_for > penalties_against)
        points_from_match.losses = int(penalties_for < penalties_against)
    else:
        points_from_match.draws = 1

    # Relleno los demas campos:
    points_from_match.points = (
        points_from_match.wins * POINTS_WIN
        + points_from_match.draws * POINTS_DRAW
        + points_from_match.losses * POINTS_LOSS
    )
    points_from_match.goals_for = goals_for
    points_from_match.goals_against = goals_against
    points_from_match.penalty_goals_for = penalties_for or 0
    points_from_match.penalty_goals_agains = penalties_against or 0

    return points_from_match


def _aply_points(modified: LeagueMembership, modifier: PointsFromMatch) -> None:
    modified.matches_played += 1
    modified.points += modifier.points
    modified.wins += modifier.wins
    modified.draws += modifier.draws
    modified.losses += modifier.losses
    modified.goals_for += modifier.goals_for
    modified.goals_against += modifier.goals_against
    modified.penalty_goals_for += modifier.penalty_goals_for
    modified.penalty_goals_against += modifier.penalty_goals_agains


# Funcion que obtiene memberships, y las actualiza,
# sin guardarlas en la base de datos
async def update_league_membership(db: AsyncSession, match: Match) -> None:
    if match.type != MatchType.LEAGUE or match.league_id is None:
        return  # los amistosos no tocan membership

    league_memberships = (  # me traigo dos memberships, la de local y la de visitante
        (
            await db.execute(
                select(LeagueMembership)
                .where(
                    LeagueMembership.league_id == match.league_id,
                    LeagueMembership.club_id.in_([match.home_club_id, match.away_club_id]),
                )
                .with_for_update()  # para evitar raceConditions
            )
        )
        .scalars()
        .all()
    )

    by_club: dict[str, LeagueMembership] = {m.club_id: m for m in league_memberships}

    home_membership = by_club.get(match.home_club_id)
    away_membership = by_club.get(match.away_club_id)

    if home_membership is None or away_membership is None:
        raise NotFoundError("No se ha encontrado alguno de los clubes del partido")

    points_from_match_home = _calculate_match_points(
        match.home_score, match.away_score, match.home_penalty_score, match.away_penalty_score
    )
    points_from_match_away = _calculate_match_points(
        match.away_score, match.home_score, match.away_penalty_score, match.home_penalty_score
    )

    _aply_points(home_membership, points_from_match_home)

    _aply_points(away_membership, points_from_match_away)


# -------- Auxiliares para actualizar ClubStatistics al terminar un partido ------


def _aply_statistics(modified: ClubStatistics, modifier: PointsFromMatch) -> None:
    modified.matches_played += 1
    modified.points += modifier.points
    modified.wins += modifier.wins
    modified.draws += modifier.draws
    modified.losses += modifier.losses
    modified.goals_for += modifier.goals_for
    modified.goals_against += modifier.goals_against
    modified.penalty_goals_for += modifier.penalty_goals_for
    modified.penalty_goals_against += modifier.penalty_goals_agains


# Funcion que obtiene ClubStatistics, y las actualiza,
# sin guardarlas en la base de datos
async def update_club_statistics(db: AsyncSession, match: Match) -> None:

    if match.type != MatchType.LEAGUE or match.league_id is None:
        return  # Los amistosos no cuentan

    league = await db.get(League, match.league_id)
    if league is None:
        raise NotFoundError("No se ha encontrado la liga")

    if league.is_private:
        return  # Ligas privadas tampoco cuentan

    # Clubs (los dos clubs a los que tengo que actualizarle las stats)
    clubs_ids_list = [match.home_club_id, match.away_club_id]

    # Obtengo el stat del club home y el club away, es una lista de dos elementos
    stats_list = (
        (
            await db.execute(
                select(ClubStatistics)
                .where(ClubStatistics.club_id.in_(clubs_ids_list))
                .order_by(ClubStatistics.club_id)  # siempre en el mismo orden para evitar deadlock
                .with_for_update()  # Para evitar condiciones de carrera
            )
        )
        .scalars()
        .all()
    )

    # diccionario club.id -> stat del club
    by_club: dict[str, ClubStatistics] = {s.club_id: s for s in stats_list}

    if match.home_club_id not in by_club or match.away_club_id not in by_club:
        raise NotFoundError("No se han encontrado las estadisticas de alguno de los clubes")

    home_points = _calculate_match_points(
        match.home_score, match.away_score, match.home_penalty_score, match.away_penalty_score
    )
    away_points = _calculate_match_points(
        match.away_score, match.home_score, match.away_penalty_score, match.home_penalty_score
    )

    _aply_statistics(by_club[match.home_club_id], home_points)
    _aply_statistics(by_club[match.away_club_id], away_points)
